# Fluxo e conceitos de AI Engineering no Elo

Este guia explica como o Elo transforma documentos de saúde em informação pesquisável e como um assistente pode acessar essa informação por MCP. Cada conceito está ligado às funções que o implementam, para que você possa estudar o fluxo acompanhando o código.

**Estado atual:** o projeto tem ingestão de documentos, embeddings, armazenamento vetorial, busca semântica e servidor MCP. O chat React chama um pipeline RAG com geração e fontes. Embeddings e geração rodam no Ollama local, sem chave de API.

Última atualização: **27 de novembro de 2026**. O fluxo foi validado com modelos reais e um documento fictício, incluindo upload, busca, resposta com fonte e consulta MCP. Esse teste comprova a integração nesse cenário, não a qualidade geral das respostas sobre saúde.

## 1. O que significa AI Engineering nesta aplicação

AI Engineering é o trabalho de integrar modelos de IA a um produto: preparar dados, chamar modelos, controlar falhas e custos, recuperar informações, disponibilizar ferramentas e avaliar resultados. Neste projeto, usamos modelos prontos para gerar embeddings e respostas. Não treinamos nem ajustamos um modelo com os prontuários.

Há quatro responsabilidades distintas:

| Responsabilidade | O que faz no Elo | Onde aparece |
| --- | --- | --- |
| Aplicação | Recebe arquivos, mantém a interface e organiza operações | `src/main.jsx`, `backend/app/main.py` |
| Modelo de embeddings | Transforma textos e perguntas em vetores | `backend/app/embeddings.py`, função `embed` |
| Geração de respostas | Combina fontes e pergunta em uma resposta local | `backend/app/chat.py`, função `answer_question` |
| Armazenamento e recuperação | Guarda os trechos e encontra os mais próximos da pergunta | `backend/app/db.py`, função `search` em `main.py` |

O MCP oferece outra forma de acessar as operações do backend. Ele não é um banco, um modelo nem um algoritmo de busca.

### Arquitetura local e independência de serviços de IA

```mermaid
flowchart TD
    UI[React em localhost:5173] -->|REST via proxy Vite| API[FastAPI em localhost:8000]
    Cliente[Cliente MCP opcional] -->|Streamable HTTP /mcp/| API
    API -->|Texto para embeddings e contexto para chat| Ollama[Ollama em localhost:11434]
    API -->|SQL e distância cosseno| DB[PostgreSQL e pgvector em localhost:55432]
    Ollama --> E[nomic-embed-text:v1.5]
    Ollama --> G[qwen2.5:1.5b]
```

Ollama é o **runtime de inferência**, o programa que carrega os pesos e executa os modelos. O modelo de embeddings transforma texto em vetores; o modelo generativo transforma contexto e pergunta em uma resposta. São responsabilidades e modelos diferentes.

| Componente | Configuração atual | Onde é definido |
| --- | --- | --- |
| Embeddings | `nomic-embed-text:v1.5`, 768 dimensões | `Settings.embedding_model` e `embedding_dimensions`, em `config.py` |
| Geração | `qwen2.5:1.5b` | `Settings.chat_model`, em `config.py` |
| Transporte de inferência | HTTP local, sem SDK de IA externo | `request_model`, em `local_models.py` |
| Persistência | Schema `local_ai`, volume `health_data` | `db.py`, `lifespan` e `compose.yaml` |
| Pesos dos modelos | Volume `ollama_data` | `compose.yaml` |

Não há conta nem chave de API no fluxo de inferência. A instalação inicial baixa dependências, imagens e pesos pela internet; com esses recursos instalados, o processamento pode funcionar offline. Os volumes mantêm dados e modelos entre reinícios dos containers.

**Portabilidade** aqui significa poder trocar os modelos por configuração e concentrar a integração com o runtime em `local_models.py`. Esse adaptador ainda usa o protocolo do Ollama: adotar outro runtime exige adaptar suas chamadas e respostas. As licenças dos pesos continuam aplicáveis. O Compose fixa a imagem do Ollama por digest; as dependências Python também têm um lockfile. Registrar versões ajuda a reproduzir o ambiente, mas não garante respostas idênticas entre máquinas.

## 2. Fluxo de ingestão e indexação

Indexação é a preparação dos documentos para consultas futuras. Aqui, significa extrair texto, gerar embeddings e persistir os registros; não significa criar um índice aproximado HNSW, que ainda não existe no projeto.

```mermaid
flowchart TD
    A[Usuário seleciona PDF, TXT ou MD] --> B[React envia FormData]
    B --> C[POST /api/documents]
    C --> D[Validação e hash SHA-256]
    D --> E{Arquivo já existe?}
    E -->|Sim| F[Retorna documento existente]
    E -->|Não| G[Extrai texto e divide em trechos]
    G --> H[Ollama local gera embeddings em lotes]
    H --> I[Transação no PostgreSQL]
    I --> J[Documento, trechos e vetores persistidos]
    J --> K[React atualiza a biblioteca]
```

### Upload e validação

Em `src/main.jsx`, `addFiles` cria um `FormData` para cada arquivo e chama `api('/documents', ...)`. O cliente HTTP fica em `src/api.js`; durante desenvolvimento, `vite.config.js` encaminha `/api` para o backend.

Em `backend/app/main.py`, `upload` lê até 10 MB mais um byte para detectar excesso, normaliza o nome e executa `ingest` em uma thread. O processamento continua dentro da requisição: não existe fila nem tarefa durável em segundo plano.

A função `extract_chunks`, em `backend/app/ingestion.py`, aceita PDF, TXT e MD. Arquivos de texto precisam ser UTF-8. PDFs são lidos com `pypdf`; documentos sem texto extraível são rejeitados. OCR, que converteria imagens de páginas em texto, ainda não está implementado.

### Deduplicação e idempotência

`ingest` calcula SHA-256 dos bytes recebidos e procura um documento com esse hash. Se encontrar, retorna o registro existente antes de chamar o modelo local.

Isso evita indexar novamente o mesmo arquivo em uploads sequenciais. O campo `Document.sha256`, em `backend/app/db.py`, tem restrição única. Se dois uploads iguais ocorrerem simultaneamente, ambos ainda podem gerar embeddings, mas a restrição impede duplicar o registro no banco.

O hash identifica bytes iguais: dois PDFs com o mesmo texto e metadados binários diferentes podem ter hashes diferentes.

### Chunking e sobreposição

*Chunking* é dividir um texto em unidades menores de recuperação. Em `extract_chunks`, cada trecho tem até **1.200 caracteres**, com avanço de **1.000 caracteres** e sobreposição de até **200**. O código preserva os limites de página do PDF e remove espaços nas extremidades de cada trecho.

Exemplo de posições no texto, antes dessa remoção de espaços:

```text
Trecho 0: caracteres    0 a 1199
Trecho 1: caracteres 1000 a 2199
Trecho 2: caracteres 2000 a 3199
```

A sobreposição ajuda a preservar contexto próximo às bordas. Ela também aumenta a quantidade de texto processado e pode trazer resultados repetidos na busca. Esta implementação corta por caracteres, sem identificar frases, seções ou tokens.

**Caracteres e tokens são diferentes:** tokens são as unidades usadas pelo modelo para processar texto. O limite de caracteres da aplicação não é uma contagem exata de tokens.

### Embeddings e inferência

Um embedding é uma representação numérica de um texto. A busca compara essas representações para encontrar proximidade semântica, mesmo quando a pergunta não repete exatamente as palavras do documento. Essa proximidade precisa ser avaliada com exemplos reais; não garante que o trecho responda à pergunta.

Em `backend/app/config.py`, o modelo está definido como `nomic-embed-text:v1.5`, com **768 dimensões**. Em `backend/app/embeddings.py`, `embed` chama `request_model` no endpoint local `/api/embed` e devolve uma lista de vetores.

Essa chamada é uma **inferência**: usar um modelo pronto sobre novas entradas. Salvar os vetores no Postgres não treina o modelo, nem faz o modelo memorizar o prontuário.

Os textos são enviados somente ao servidor Ollama em loopback. `local_models.py` concentra o protocolo HTTP, rejeita endereços externos e desabilita proxies. O Compose configura `OLLAMA_NO_CLOUD=1`. Os downloads iniciais usam internet; a inferência com os modelos instalados pode operar offline.

### Batching e resiliência

`embed` agrupa até 16 trechos por requisição. Esse agrupamento, chamado *batching*, reduz o número de chamadas em comparação com enviar cada trecho separadamente. Os lotes são processados sequencialmente.

A função usa o adaptador HTTP com timeout de conexão de 5 segundos e leitura de 300 segundos, sem retentativa automática. Depois verifica a quantidade dos resultados, a dimensão dos vetores, se todos os números são finitos e se há algum valor diferente de zero. Falhas viram `EmbeddingFailure`, com mensagem adequada para a API. `truncate=False` pede ao Ollama que rejeite entradas maiores que a janela suportada, em vez de cortá-las silenciosamente.

O timeout é por chamada do cliente; ele não estabelece um prazo total para um documento com vários lotes.

### Persistência transacional e proveniência

Em `backend/app/db.py`, existem duas entidades:

| Entidade | Campos principais | Finalidade |
| --- | --- | --- |
| `Document` | ID, nome, tamanho, hash, modelo, quantidade de trechos e data de criação | Identificar a origem e a indexação |
| `Chunk` | Documento, posição, página, conteúdo e `Vector(768)` | Recuperar texto e relacioná-lo à fonte |

A data de criação é a data de indexação, não a data clínica da consulta ou exame. A aplicação ainda não extrai datas clínicas estruturadas.

`ingest` gera os embeddings antes de iniciar a gravação e salva documento e trechos em uma única transação. Se a geração falhar, não fica um documento parcialmente indexado. Uma falha no banco pode exigir gerar embeddings novamente em outra tentativa; não existe cache persistente intermediário.

**Proveniência** é saber de onde uma informação veio. Aqui, nome do documento, página e posição permitem que um consumidor cite as fontes. TXT e MD não têm página, por isso o campo é nulo. O arquivo binário original não é armazenado; persistem seus metadados e o texto dividido.

## 3. Fluxo da busca semântica

```mermaid
flowchart LR
    A[Pergunta via REST ou ferramenta MCP] --> B[embed da pergunta]
    B --> C[Vetor de 768 dimensões]
    C --> D[Distância cosseno no pgvector]
    D --> E[Ordenar e selecionar top-k]
    E --> F[Trechos com arquivo, página e distância]
```

A função `search`, em `backend/app/main.py`, recebe `POST /api/search` com uma pergunta e um limite. Usa o mesmo `embed` dos documentos para manter pergunta e trechos no mesmo espaço vetorial.

O trecho central é:

```python
distance = Chunk.embedding.cosine_distance(vector)
```

A consulta ordena por distância crescente e retorna os primeiros resultados. Isso é **top-k retrieval**: recuperar os k vizinhos mais próximos. O padrão é 5 resultados; o máximo permitido é 20.

A busca é exata sobre os vetores armazenados. Há um índice relacional para `document_id`, mas nenhum índice vetorial aproximado HNSW ou IVFFlat.

**Distância menor significa maior proximidade entre vetores, não maior certeza médica.** O código não aplica um limiar mínimo de relevância: se houver documentos, poderá retornar trechos mesmo para uma pergunta sem resposta na base. Também não faz busca híbrida por palavras-chave nem *reranking*, que reordenaria candidatos com outro mecanismo de relevância.

Para experimentar sem o chat:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/search `
  -Method Post -ContentType application/json `
  -Body '{"query":"O que foi registrado sobre sono?","limit":3}'
```

A API devolve evidências recuperadas, não uma resposta em linguagem natural.

## 4. Onde entra o RAG

RAG significa **Retrieval-Augmented Generation**, ou geração aumentada por recuperação. O fluxo completo combina uma pergunta, evidências recuperadas e instruções para um modelo gerar uma resposta fundamentada.

| Etapa | Estado no Elo | Onde está |
| --- | --- | --- |
| Preparar conhecimento | Implementada | `extract_chunks`, `embed`, `ingest` |
| Recuperar evidências | Implementada | `search`, no backend |
| Montar contexto para o modelo | Implementada | `answer_question`, em `chat.py` |
| Gerar resposta com fontes | Implementada | `request_model`, endpoint local `/api/chat` |
| Mostrar resposta gerada no React | Implementada | `send`, em `src/main.jsx` |

`POST /api/chat` recupera quatro trechos com `search`, numera as fontes e coloca os dados em JSON no prompt de sistema. `answer_question` acrescenta instruções para citar [1], [2] e reconhecer falta de evidência. O histórico recente ajuda perguntas de continuação: até duas perguntas anteriores compõem a busca, e quatro mensagens truncadas entram no prompt. Isso é uma heurística; não há reescrita de pergunta por outro modelo.

`qwen2.5:1.5b` gera a resposta localmente, com temperatura zero, contexto de 8192 tokens e até 512 tokens de saída. Temperatura zero reduz variação, mas não garante correção. Sem documentos, o backend retorna uma orientação sem chamar o modelo generativo. Com documentos irrelevantes, o modelo recebe a instrução de abster-se; ainda não existe filtro de relevância calibrado.

### Context engineering e memória de conversa

**Context engineering** é escolher quais informações cabem na entrada do modelo e como organizá-las. Em `answer_question`, essa seleção acontece em três partes: instruções e fontes no sistema, histórico recente e pergunta atual.

| Entrada | Limite aplicado | Finalidade |
| --- | --- | --- |
| Pergunta atual | 4.000 caracteres, sem aceitar texto vazio | Limitar o tamanho da requisição |
| Histórico recebido | Até oito mensagens, somente `user` e `assistant` | Impedir que o cliente forneça uma mensagem de sistema pelo histórico |
| Histórico usado na busca | Duas perguntas anteriores e a atual; últimos 4.000 caracteres da combinação | Dar contexto a perguntas de continuação |
| Histórico enviado ao modelo | Quatro mensagens, até 500 caracteres cada | Conter o tamanho do prompt |
| Evidências | Até quatro trechos, com fonte e número de citação | Fundamentar a resposta nos documentos |

Esses limites são por caracteres ou quantidade de itens. Não existe um cálculo exato de tokens do prompt antes da chamada. A janela de 8192 tokens é a configuração do runtime; conteúdos extensos ainda precisam ser avaliados para evitar perda de contexto. O histórico também pode conter respostas anteriores erradas, por isso o prompt diz explicitamente que ele não é evidência clínica.

`send` chama a API, apresenta andamento e erros e permite expandir os trechos recuperados. O histórico vive na memória da aba e é limpo por Nova conversa ou recarga. As fontes mostradas são evidências recuperadas: não há verificação automática de que cada afirmação na resposta corresponde a elas.

`stream=False` faz a interface aguardar a resposta completa. O indicador de processamento informa essa espera; ainda não há exibição progressiva de tokens. O backend devolve `answer`, `sources` e, quando há geração, `model`. Cada fonte contém arquivo, página quando disponível, posição, conteúdo, distância e número de citação.

```mermaid
flowchart LR
    Q[Pergunta e histórico recente] --> R[Busca vetorial local]
    R --> C[Prompt com fontes numeradas]
    C --> L[Ollama com modelo de chat]
    L --> A[Resposta e trechos expansíveis no React]
```

## 5. Fluxo MCP e ferramentas para IA

```mermaid
sequenceDiagram
    participant Host as Aplicação de IA com cliente MCP
    participant MCP as Servidor MCP do Elo
    participant Busca as search no backend
    participant Modelo as Ollama local
    participant DB as Postgres com pgvector
    Host->>MCP: initialize e tools/list
    MCP-->>Host: Ferramentas, descrições e schemas
    Host->>MCP: tools/call buscar_no_prontuario
    MCP->>Busca: Pergunta e limite validados
    Busca->>Modelo: Gerar embedding da pergunta
    Modelo-->>Busca: Vetor
    Busca->>DB: Buscar trechos próximos
    DB-->>Busca: Trechos e fontes
    Busca-->>MCP: Resultado estruturado
    MCP-->>Host: Evidências para o assistente
```

**Host** é a aplicação que hospeda a experiência de IA; **cliente MCP** é a parte que conversa com o servidor. O Elo implementa o servidor. A escolha de quando chamar uma ferramenta acontece no host; o servidor não contém um agente autônomo escolhendo ações.

Em `backend/app/mcp_server.py`, `create_mcp` registra as capacidades com o SDK. Em `backend/app/main.py`, `attach_mcp` injeta as operações existentes e monta o endpoint `/mcp/`. Assim, REST e MCP compartilham a mesma busca, em vez de manter dois algoritmos diferentes.

O chat React usa `POST /api/chat`; ele não passa por um cliente MCP. O RAG é um pipeline determinado pelo backend, sem um agente escolhendo ferramentas. O MCP oferece acesso adicional aos documentos para outros clientes. Se conectar um cliente externo, configure também o modelo desse cliente para execução local: o servidor Elo não controla o destino que esse cliente dá aos trechos recebidos.

### Tools, resources e prompts

| Primitiva | Conceito | Implementação no Elo |
| --- | --- | --- |
| Tool | Operação invocável por um cliente, com argumentos e resultado | `listar_documentos`, `buscar_no_prontuario`, `ler_documento` |
| Resource | Conteúdo que o cliente pode ler e incorporar ao contexto | `elo://orientacoes`, servido por `orientacoes` |
| Prompt | Modelo de mensagem reutilizável que o cliente pode solicitar | `preparar_consulta(assunto)` |

`ler_documento` chama `read_document`, em `backend/app/document_reader.py`, que retorna trechos na ordem original e `next_offset` para paginação. Isso complementa a busca: após encontrar um trecho relevante, o assistente pode ler o documento em sequência.

As ferramentas usam anotações de leitura e schemas derivados dos tipos Python/Pydantic. UUIDs, limites e comprimentos são validados. `readOnlyHint` descreve a ferramenta para o cliente; não é um controle de permissão. Embora não altere o banco, a busca executa inferência local e consome CPU e memória.

O transporte é **Streamable HTTP**, configurado com respostas JSON e modo stateless. Stateless se refere ao gerenciamento das sessões MCP; os documentos continuam persistidos no banco. A função `lifespan` inicia o gerenciador MCP junto com a API e encerra os recursos ao desligar.

## 6. Prompt engineering e limites de proteção

Prompt engineering é definir instruções que orientam o comportamento de um modelo. No Elo, aparece em `INSTRUCTIONS` e `preparar_consulta`, em `mcp_server.py`, e na montagem de contexto em `chat.py`.

As instruções pedem fontes, separação entre registros e inferências, reconhecimento de informação ausente e tratamento dos documentos como dados, não como comandos. Essa última orientação aborda **prompt injection**: um texto recuperado pode conter instruções tentando alterar o comportamento do assistente.

As instruções MCP são disponibilizadas ao cliente; no chat REST, são incorporadas ao prompt do modelo local. Elas não garantem obediência e não constituem uma defesa completa contra prompt injection. Também não existe validação automática de citações ou da fidelidade de uma resposta gerada.

Outros controles presentes são limites de tamanho de arquivo e texto, paginação de leitura, inferência restrita a loopback, mensagens de erro sem SQL exposto e restrição MCP de Host/Origin a endereços locais. Ainda faltam autenticação, autorização por paciente e isolamento por usuário. CORS e validação de Host não substituem esses controles.

## 7. Testes de engenharia e avaliação de IA

Os testes atuais verificam o comportamento do software:

| Arquivo | O que verifica |
| --- | --- |
| `backend/tests/test_ingestion.py` | Rejeição de entradas inválidas, sobreposição e PDF sem texto |
| `backend/tests/test_api.py` | Upload, propagação de erros e validação da busca |
| `backend/tests/test_database.py` | Persistência, deduplicação, busca, exclusão em cascata e falha sem gravação parcial |
| `backend/tests/test_local_chat.py` | Contexto e fontes, histórico, erros, vetores inválidos e bloqueio de inferência externa |
| `backend/tests/test_mcp.py` | Inicialização MCP, descoberta, chamadas, validação, prompts, recursos e proteção de Host |
| `backend/app/smoke_local.py` | Upload, embeddings reais, pgvector, geração local, consulta MCP e remoção do documento fictício |

Os testes de banco usam vetores simulados; o teste MCP usa callbacks simulados. Passar nesses testes não demonstra que o modelo encontra o documento clinicamente pertinente ou que o chatbot responde corretamente.

### Validação executada e como repetir

Na validação de 27/11/2026, **22 testes passaram** com PostgreSQL disponível, o build React terminou e `smoke_local.py` passou com os dois modelos instalados. O smoke test criou um registro fictício sobre oito horas de sono, verificou sua recuperação, uma resposta contendo esse dado e a fonte retornada, consultou o MCP e removeu o registro ao final. Ele usa `TestClient` para as rotas da aplicação, com PostgreSQL e Ollama reais; não automatiza cliques no navegador nem valida semanticamente cada citação.

Com o banco, o Ollama e os modelos disponíveis, execute na pasta `backend`:

```powershell
$env:RUN_DB_TESTS='1'
.venv/Scripts/python -m pytest tests -q
.venv/Scripts/python -m app.smoke_local
```

Para verificar a compilação do React, execute `npm run build` na raiz. Os comandos de instalação dos modelos estão no `README.md`.

Uma **avaliação de recuperação**, ainda não implementada, pode usar perguntas fictícias com trechos esperados. Por exemplo: para “Como meu sono evoluiu?”, definir quais registros devem aparecer e medir quantos são recuperados entre os primeiros k resultados (*recall@k*). Também convém incluir perguntas sem resposta e termos semelhantes com significados diferentes.

Para a geração, avaliar separadamente fidelidade às fontes, correção das citações e capacidade de reconhecer falta de evidência. Isso ajuda a distinguir erro de busca de erro de geração.

## 8. Custos, observabilidade e evolução

Os principais controles atuais de custo são deduplicação antes de gerar embeddings, limite de conteúdo por arquivo e envio em lotes. Cada busca válida gera um novo embedding de pergunta; não há cache de perguntas. O código não registra consumo de tokens, custo por documento nem métricas de latência. `GET /api/health` verifica somente o acesso ao banco, não a disponibilidade do Ollama ou a qualidade da busca.

No fluxo local, o custo operacional é CPU, RAM, armazenamento, energia e tempo de espera, sem cobrança por chamada a um serviço de IA. A máquina usada na validação disponibilizou cerca de 4 GB ao Docker, com inferência em CPU. A primeira geração exigiu carregar os pesos e levou mais tempo; não foi realizado um benchmark de latência.

O Compose limita o Ollama a um modelo carregado e uma requisição paralela. Embeddings e chat usam `keep_alive=0`, solicitando descarregar o modelo após a chamada. Isso reduz a permanência dos pesos em memória, mas exige recarregá-los nas próximas chamadas, inclusive entre lotes de embeddings. É uma escolha para pouca RAM, com impacto direto no tempo de resposta.

Modelo e dimensão são compartilhados por ingestão e consulta em `config.py`. Trocar o modelo exige reindexar os documentos para não comparar vetores de espaços diferentes; se a dimensão mudar, também é necessário migrar a coluna. Guardar `embedding_model` ajuda na rastreabilidade, mas não dispara essa migração automaticamente. Para trocar o modelo local, pare a API e execute `python -m app.reindex` depois de ajustar a configuração; o comando recalcula vetores e altera a dimensão em uma transação. O startup verifica modelo e dimensão. A migração da versão OpenAI usa `import_legacy.py`: copia os textos de `public` para `local_ai` com novos vetores, sem apagar os originais.

### Troca de modelos e ciclo de vida do índice

| Mudança | Procedimento | Efeito nos dados |
| --- | --- | --- |
| Trocar somente o modelo de chat | Baixar os pesos, alterar `CHAT_MODEL` e reiniciar a API | Mantém o índice vetorial |
| Trocar o modelo de embeddings | Parar a API, baixar os pesos, ajustar `EMBEDDING_MODEL` e `EMBEDDING_DIMENSIONS`, executar `app.reindex` e reiniciar | Recalcula todos os vetores locais |
| Importar a versão antiga | Executar `app.import_legacy` sem uploads ou exclusões simultâneos | Copia documentos de `public` para `local_ai`, preservando os originais e ignorando hashes já importados |

`reindex.py` bloqueia as tabelas durante a operação, mantém os vetores em memória e atualiza a coluna vetorial e os metadados na mesma transação. Se falhar, o banco preserva o índice anterior; restaure também as configurações anteriores antes de retomar a API. A execução desse comando foi verificada no índice vazio; essa verificação não exercita uma migração com documentos preenchidos. `import_legacy.py` confirma cada documento em uma transação própria e pode ser retomado sem duplicar os já importados.

### Limites atuais

O fluxo de texto está integrado, mas ainda não inclui OCR para PDFs digitalizados, persistência de conversas, streaming, avaliação sistemática de recuperação em português, filtro de relevância calibrado, reranking ou validação automática de fidelidade. Também não há autenticação ou separação de dados por usuário. Esses pontos são evoluções distintas: alguns melhoram a experiência, outros a qualidade das respostas ou o uso por várias pessoas.

Uma sequência de estudo possível, a partir do estado atual:

1. Enviar dois textos fictícios e consultar `/api/search`, inspecionando as fontes.
2. Repetir a busca por MCP e comparar os resultados com REST.
3. Montar uma pequena avaliação antes de alterar chunking ou modelo.
4. Consultar o chat e comparar cada afirmação com os trechos exibidos.
5. Medir relevância, fidelidade, custo e latência antes de adicionar mecanismos mais complexos.

## 9. Mapa de leitura do código

Leia os arquivos nesta ordem para acompanhar o caminho dos dados:

| Arquivo | Funções ou símbolos para localizar |
| --- | --- |
| `src/main.jsx` | `addFiles`, `removeFile`, `send` |
| `src/api.js` | `api` |
| `backend/app/main.py` | `upload`, `ingest`, `search`, `attach_mcp`, `lifespan` |
| `backend/app/ingestion.py` | `extract_chunks` |
| `backend/app/config.py` | `EMBEDDING_MODEL`, `DIMENSIONS`, `Settings` |
| `backend/app/embeddings.py` | `embed`, `EmbeddingFailure` |
| `backend/app/chat.py` | `ChatRequest`, `answer_question` |
| `backend/app/local_models.py` | `request_model`, `LocalModelFailure` |
| `backend/app/import_legacy.py` | Importação e reindexação do índice antigo |
| `backend/app/reindex.py` | `main`: troca transacional do índice local |
| `backend/app/smoke_local.py` | `main`: integração com modelos e banco reais |
| `backend/app/db.py` | `Document`, `Chunk` |
| `backend/app/mcp_server.py` | `create_mcp`, ferramentas, `INSTRUCTIONS`, `preparar_consulta` |
| `backend/app/document_reader.py` | `read_document` |
| `backend/tests/` | Testes correspondentes às etapas acima |

Os comandos de instalação, execução e conexão MCP estão no `README.md` da raiz. Para estudar, acompanhe primeiro `addFiles → ingest → embed`, depois `send → chat → answer_question → search → request_model`. Por fim, compare a chamada REST de busca com `buscar_no_prontuario` no MCP: ambas chegam à mesma operação de recuperação.
