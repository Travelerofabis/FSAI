# ======= FSAI ====== #
import os, json, math, re, yaml
from typing import List, Dict, Any, Optional, Tuple
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from dotenv import load_dotenv
from openai import OpenAI
import mysql.connector

load_dotenv()

# ---------------- Config ----------------
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
if not OPENAI_API_KEY:
    raise RuntimeError("Defina OPENAI_API_KEY no .env")

client = OpenAI(api_key=OPENAI_API_KEY)

GEN_MODEL   = os.getenv("GEN_MODEL", "gpt-4o-mini")             # corrigido
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")

MYSQL_HOST = os.getenv("MYSQL_HOST", "45.33.0.225")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.getenv("MYSQL_USER", "ia")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "")
if not MYSQL_DATABASE:
    raise RuntimeError("Defina MYSQL_DATABASE no .env")

MAX_ROWS          = int(os.getenv("MAX_ROWS", "200"))
TOPK_OBJECTS      = int(os.getenv("TOPK_OBJECTS", "5"))
TOPK_COLS_PER_TBL = int(os.getenv("TOPK_COLS_PER_TBL", "6"))
SCHEMA_PATH       = os.getenv("SCHEMA_PATH", "schema.yaml")

# bloqueio de DDL/DML e operações perigosas
SQL_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|TRUNCATE|GRANT|REVOKE|CREATE|REPLACE|LOAD\s+DATA|INFILE|OUTFILE)\b",
    re.I,
)

# ---------------- Modelos ----------------
class AskBody(BaseModel):
    user_id: str
    department: Optional[str] = None
    prompt: str
    lang: str = "pt-BR"
    audience: Optional[str] = "executivo"        # "executivo" | "gestor" | "operacional"
    persona: Optional[str]  = "negocios"         # "negocios" | "dados" | "consultor"

# ---------------- Util: Embeddings ----------------
def embed_texts(texts: List[str]) -> List[List[float]]:
    resp = client.embeddings.create(model=EMBED_MODEL, input=texts)
    return [d.embedding for d in resp.data]

def cosine(a: List[float], b: List[float]) -> float:
    dot = sum(x*y for x,y in zip(a,b))
    na = math.sqrt(sum(x*x for x in a)) + 1e-12
    nb = math.sqrt(sum(y*y for y in b)) + 1e-12
    return dot/(na*nb)

# ---------------- Catálogo RAG ----------------
with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
    ALLOWLIST = yaml.safe_load(f)

OBJ_INDEX: List[Dict[str, Any]] = []
def build_index():
    items = []
    for ds in ALLOWLIST.get("datasets", []):
        ds_name = ds["name"]
        for t in ds.get("tables", []):
            t_name = t["name"]
            t_desc = t.get("description", "")
            items.append({
                "kind": "table",
                "ds": ds_name,
                "table": t_name,
                "col": None,
                "text": f"{ds_name}.{t_name}: {t_desc}".strip()
            })
            for c in t.get("columns", []):
                c_name = c["name"]
                c_desc = c.get("description", "")
                items.append({
                    "kind": "column",
                    "ds": ds_name,
                    "table": t_name,
                    "col": c_name,
                    "text": f"{ds_name}.{t_name}.{c_name}: {c_desc}".strip()
                })
    embs = embed_texts([it["text"] for it in items]) if items else []
    for it, e in zip(items, embs):
        it["emb"] = e
    return items

OBJ_INDEX = build_index()

def retrieve_schema_objects(prompt: str, topk_tables: int = TOPK_OBJECTS) -> Dict[str, Any]:
    """Seleciona tabelas/colunas mais relevantes ao prompt."""
    if not OBJ_INDEX:
        return {"tables": []}
    q_emb = embed_texts([prompt])[0]
    scored = [(cosine(q_emb, it["emb"]), it) for it in OBJ_INDEX]
    scored.sort(key=lambda x: x[0], reverse=True)

    table_map: Dict[Tuple[str,str], Dict[str, Any]] = {}
    for _, it in scored:
        key = (it["ds"], it["table"])
        if key not in table_map:
            table_map[key] = {"ds": it["ds"], "table": it["table"], "table_score": 0.0, "cols": []}
        if it["kind"] == "table":
            table_map[key]["table_score"] = max(table_map[key]["table_score"], 1.0)
        else:
            table_map[key]["cols"].append({"name": it["col"], "text": it["text"]})

    ranked_tables = sorted(table_map.values(), key=lambda x: (len(x["cols"]), x["table_score"]), reverse=True)
    ranked_tables = ranked_tables[:topk_tables]
    for t in ranked_tables:
        t["cols"] = t["cols"][:TOPK_COLS_PER_TBL]
    return {"tables": ranked_tables}

# ---------------- SQL (Geração e Execução) ----------------
def sanitize_sql(sql: str) -> str:
    s = sql.strip()
    # bloqueia múltiplas instruções (qualquer ; que não seja apenas no final)
    if ";" in s.rstrip(";"):
        raise ValueError("Múltiplas instruções não são permitidas.")
    if SQL_FORBIDDEN.search(s):
        raise ValueError("Comando SQL proibido (DDL/DML).")
    if not re.match(r"^\s*SELECT\b", s, re.I):
        raise ValueError("Apenas SELECT é permitido.")
    if re.search(r"\bLIMIT\s+\d+\b", s, re.I) is None:
        s = f"{s} LIMIT {MAX_ROWS}"
    return s

def llm_generate_sql(prompt: str, schema_hint: Dict[str, Any]) -> str:
    """Gera SQL seguro SOMENTE com os objetos do schema.yaml (whitelist)."""
    lines = []
    for t in schema_hint.get("tables", []):
        ds, tb = t["ds"], t["table"]
        col_list = ", ".join([c["name"] for c in t["cols"]]) if t["cols"] else "*"
        lines.append(f"{ds}.{tb}({col_list})")
    hint = "\n".join(lines) if lines else "(nenhum)"

    system = (
        "Gere um SELECT seguro, usando APENAS os objetos listados abaixo. "
        "Proibido DDL/DML. Utilize apelidos simples quando necessário. "
        f"Objetos permitidos:\n{hint}\n"
        f"Restrições: use apenas tabelas/colunas listadas; aplique LIMIT {MAX_ROWS}; responda apenas com SQL puro."
    )

    out = client.chat.completions.create(
        model=GEN_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": f"Pergunta do negócio: {prompt}"}
        ],
        temperature=0
    )
    sql = out.choices[0].message.content.strip()
    return sanitize_sql(sql)

def run_sql(sql: str) -> List[Dict[str, Any]]:
    """Executa consulta no MySQL DW (somente SELECT)"""
    conn = mysql.connector.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=MYSQL_DATABASE,
        connection_timeout=5,
    )
    cur = conn.cursor(dictionary=True)
    cur.execute(sql)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows[:MAX_ROWS]

# ---------------- Contexto e Resposta ----------------
def build_context(prompt: str, schema_hint: Dict[str, Any], preview_rows: List[Dict[str, Any]]) -> str:
    schema_txt = []
    for t in schema_hint.get("tables", []):
        ds, tb = t["ds"], t["table"]
        cols = ", ".join([c["name"] for c in t["cols"]]) if t["cols"] else "*"
        schema_txt.append(f"- Objeto de dados: {ds}.{tb} (colunas relevantes: {cols})")
    preview = json.dumps(preview_rows[:20], ensure_ascii=False, indent=2)

    return (
        "### Objetos de dados selecionados (RAG de catálogo)\n"
        + "\n".join(schema_txt)
        + "\n\n### Amostra do conjunto retornado (até 20 linhas)\n"
        + preview
        + "\n\n### Observações para o redator\n"
        "- Use apenas o que aparece acima.\n"
        "- NÃO cite SQL, e evite nomes crus de colunas/tabelas na resposta final.\n"
        "- Traduza métricas para linguagem de negócio (ex.: 'aulas concluídas', 'meta atingida', 'variação %').\n"
    )

_SQL_MARKERS = [" select ", " from ", " where ", " group by ", " order by ", " join ", " having "]

def guard_answer(answer: str, context: str) -> str:
    """Evita respostas com cheiro de SQL ou referências indevidas a arquivos externos."""
    a = answer.lower()
    # Bloqueia bloco de código / SQL explícito
    if "```" in a or "`select" in a or any(k in a for k in _SQL_MARKERS):
        return ("Para manter a resposta orientada ao negócio, o detalhamento técnico (SQL/nomes de colunas) foi omitido. "
                "Com base nos dados disponíveis, os resultados foram sumarizados acima. Se precisar, refine a pergunta "
                "indicando período, unidade, turma ou outra segmentação de interesse.")
    # Evita citar arquivos externos se não estão no contexto
    suspicious = [".pdf", ".docx", ".txt", "file://", " c:\\", "/home/", "/users/"]
    if any(s in a for s in suspicious) and not any(s in context.lower() for s in suspicious):
        return ("Não há menção a documentos externos no contexto. Os resultados acima refletem exclusivamente "
                "as tabelas e a amostra do DW.")
    return answer

def _persona_preamble(persona: str) -> str:
    if persona == "dados":
        return ("Você atua como ANALISTA DE DADOS sênior: checa coerência, contextualiza métricas "
                "e explica variações com cuidado estatístico.")
    if persona == "consultor":
        return ("Você atua como CONSULTOR INTERNO do negócio: interpreta números, liga com metas e "
                "propõe ações concretas para atingir objetivos (ex.: metas de aulas atingidas).")
    # default: negocios
    return ("Você atua como ANALISTA DE NEGÓCIOS sênior: foco em clareza executiva e tomada de decisão.")

def _audience_tone(audience: str) -> str:
    if audience == "operacional":
        return ("Mais granularidade quando necessário, porém SEM termos de banco. Não incluir SQL.")
    if audience == "gestor":
        return ("Equilíbrio entre síntese e algum detalhe; evite jargão técnico; nada de SQL.")
    # default: executivo
    return ("Seja conciso e direto, orientado a decisão; nada de jargão técnico; não incluir SQL.")

def answer_natural_language(prompt: str, context: str, lang: str, audience: str, persona: str) -> str:
    system = (
        f"{_persona_preamble(persona)} "
        f"{_audience_tone(audience)} "
        "Use APENAS o 'Contexto' fornecido; se faltar algo, diga explicitamente que não há dados suficientes. "
        "PROIBIDO: incluir SQL, nomes crus de colunas/tabelas, trechos entre crases, jargão de banco."
        "\nFormate a saída exatamente neste ESQUEMA (sem títulos extras):\n"
        "1) Resumo executivo: 1–3 frases diretas respondendo à pergunta.\n"
        "2) Principais achados: 3–6 bullets com números comparáveis (percentuais, médias, totais) e insights.\n"
        "3) Detalhes e leitura dos dados: 1–2 parágrafos interpretando os números e o contexto do negócio.\n"
        "4) Limitações e lacunas: o que NÃO dá para concluir com o contexto atual.\n"
        "5) Próximos passos sugeridos: 2–4 ações práticas (ex.: segmentar período, turma/unidade, metas de aulas atingidas, etc.).\n"
        "Regras de estilo: números legíveis; nada de siglas sem explicar; nada de promessas; tom profissional e objetivo."
    )
    user = f"Pergunta do negócio: {prompt}\n\nContexto:\n{context}\n\nResponda em {lang}."
    out = client.chat.completions.create(
        model=GEN_MODEL,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=0.25
    )
    return out.choices[0].message.content.strip()

# ---------------- API ----------------
app = FastAPI(title="RAG para DW (MySQL) — Analista de Negócios/Dados", version="1.2")

@app.post("/ask")
def ask(body: AskBody):
    # Pequena proteção contra prompts gigantes
    if len(body.prompt) > 8000:
        raise HTTPException(status_code=400, detail="Prompt muito longo. Resuma sua pergunta.")

    schema_hint = retrieve_schema_objects(body.prompt, topk_tables=TOPK_OBJECTS)

    # Caso sem objetos relevantes
    if not schema_hint.get("tables"):
        context = "### Objetos de dados selecionados\n(nenhum)\n\n### Amostra\n(nenhuma)"
        answer = answer_natural_language(body.prompt, context, lang=body.lang,
                                         audience=body.audience or "executivo",
                                         persona=body.persona or "negocios")
        answer = guard_answer(answer, context)
        return {"answer": answer, "sources": [], "row_count": 0}

    # Gera SQL seguro
    try:
        sql = llm_generate_sql(body.prompt, schema_hint)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Erro ao gerar SQL seguro: {e}")

    # Executa no DW
    try:
        rows = run_sql(sql)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao executar consulta no DW: {e}")

    # Monta contexto e redige resposta
    context = build_context(body.prompt, schema_hint, rows)
    answer = answer_natural_language(body.prompt, context,
                                     lang=body.lang,
                                     audience=body.audience or "executivo",
                                     persona=body.persona or "negocios")
    answer = guard_answer(answer, context)
    sources = [f"{t['ds']}.{t['table']}" for t in schema_hint["tables"]]

    return {
        "answer": answer,
        "sources": sources,
        "row_count": len(rows),
        "meta": {
            "objects_used": schema_hint["tables"],
            "limit": MAX_ROWS
        }
    }
