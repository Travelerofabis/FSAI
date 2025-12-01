# FSAI – Módulo de Análise Inteligente para Data Warehouse

##  Descrição do Módulo
O **FSAI (Fast Structured AI)** é um módulo inteligente construído para atuar como uma camada de análise, interpretação e consulta segura sobre um **Data Warehouse MySQL**, utilizando técnicas modernas de **RAG (Retrieval-Augmented Generation)** combinadas com modelos avançados da OpenAI.

Ele permite que usuários façam perguntas em linguagem natural sobre dados corporativos. O sistema identifica automaticamente os objetos relevantes do catálogo, gera uma consulta SQL segura (apenas SELECT), executa no DW e devolve uma resposta em linguagem executiva, gerencial ou operacional, conforme solicitado.

Esse módulo foi desenvolvido para ambientes corporativos que exigem **segurança, rastreabilidade, governança e clareza analítica**, impedindo instruções perigosas como `INSERT`, `UPDATE`, `DROP`, entre outras.

---

##  Tecnologias Utilizadas
- **Python 3.10+**
- **FastAPI** para criação da API REST
- **MySQL Connector** para integração com banco de dados DW
- **OpenAI GPT-4o / gpt-4o-mini** para geração de SQL e respostas em linguagem natural
- **Modelo de embeddings: text-embedding-3-small**
- **YAML** para estruturação da whitelist de objetos do DW
- **dotenv (.env)** para gestão de variáveis sensíveis
- **RAG (Catálogo)** baseado em embeddings e similaridade por cosseno

---

##  Instruções de Instalação

### 1. **Clonar o repositório**
```bash
git clone https://seu-repo/fasai.git
cd fasai
```

### 2. **Criar ambiente virtual (opcional, recomendado)**
```bash
python -m venv venv
source venv/bin/activate   # Linux/Mac
venv\Scripts\activate      # Windows
```

### 3. **Instalar dependências**
```bash
pip install -r requirements.txt
```

### 4. **Configurar variáveis de ambiente (.env)**
Crie um arquivo `.env` contendo:
```env
OPENAI_API_KEY=sua_chave
GEN_MODEL=gpt-4o-mini
EMBED_MODEL=text-embedding-3-small
MYSQL_HOST=SEU_HOST
MYSQL_USER=SEU_USUARIO
MYSQL_PASSWORD=SUA_SENHA
MYSQL_DATABASE=NOME_DO_BANCO
SCHEMA_PATH=schema.yaml
```

### 5. **Configurar o schema.yaml**
O arquivo `schema.yaml` define todos os datasets, tabelas e colunas permitidas. Exemplo:
```yaml
datasets:
  - name: dw
    tables:
      - name: vendas
        description: Tabela de vendas consolidadas
        columns:
          - name: data
          - name: valor
          - name: categoria
```

### 6. **Executar o servidor FastAPI**
```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

A API estará disponível em:
```
http://localhost:8000/docs
```

---

##  Como Usar
### Endpoint principal: `/ask`
**POST /ask** recebe um JSON como:
```json
{
  "user_id": "123",
  "department": "financeiro",
  "prompt": "Quais foram os produtos com maior crescimento este mês?",
  "lang": "pt-BR",
  "audience": "executivo",
  "persona": "negocios"
}
```

O módulo:
1. Interpreta o prompt
2. Busca tabelas e colunas relevantes (RAG)
3. Gera SQL seguro (SELECT apenas)
4. Executa no DW
5. Monta contexto e gera resposta executiva
6. Retorna insights e fontes usadas

Resposta típica:
```json
{
  "answer": "Resumo executivo...",
  "sources": ["dw.vendas"],
  "row_count": 42
}
```

---

##  Principais Funcionalidades

###  1. **RAG de Catálogo (Schema-Aware)**
- Indexa datasets, tabelas e colunas usando embeddings
- Recupera objetos relevantes por similaridade semântica

###  2. **Geração de SQL Segura**
- Apenas SELECT é permitido
- Bloqueio de:
  - INSERT, UPDATE, DELETE
  - DROP, ALTER, TRUNCATE
  - Múltiplas instruções
- LIMIT automático configurável

###  3. **Interpretação Executiva dos Dados**
- Resposta estruturada em 5 seções:
  1. Resumo executivo
  2. Principais achados
  3. Leitura dos dados
  4. Limitações
  5. Próximos passos

###  4. **Controle de Persona e Audiência**
- Personas: negócios · consultor · dados
- Audiência: executivo · gestor · operacional

###  5. **Proteções Avançadas**
- Sanitização profunda de SQL
- Filtro contra nomes crus de tabelas/colunas na resposta
- Remoção de referências externas
- Prevenção contra respostas com cheiro de SQL

###  6. **API simples, robusta e escalável**
- Ideal para integrações com dashboards, bots corporativos e sistemas internos

---

##  Integrantes da Equipe
- **José Pedro Almeida Viecili** – Engenheiro e Arquiteto do Sistema FSAI
- **Bruno Barbosa Ferreira** – Desenvolvedor e Engenheiro de Dados do Módulo

---

##  Licença
Projeto interno.

---
