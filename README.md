# Elo — Health Companion

React + Vite e API Python/FastAPI com PostgreSQL + pgvector. Protótipo local, de usuário único, sem autenticação: use dados fictícios e não exponha via ngrok/internet antes de adicionar autenticação e isolamento por usuário.

## Iniciar (PowerShell, na raiz)

```powershell
docker compose up -d db ollama
docker compose exec ollama ollama pull nomic-embed-text:v1.5
docker compose exec ollama ollama pull qwen2.5:1.5b
python -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r backend/requirements.txt
if (!(Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
```

Não há chave, conta ou API de IA paga. A internet é necessária para baixar dependências, imagens e modelos; depois a inferência funciona offline. O Compose desativa a nuvem com `OLLAMA_NO_CLOUD=1` e publica serviços somente em loopback. O adaptador HTTP rejeita endereços externos e ignora proxies do ambiente. Os modelos são descarregados da memória após cada chamada para acomodar máquinas com pouca RAM; isso aumenta a latência.

Se houver documentos da versão antiga, importe-os antes de iniciar a API (na pasta `backend`):

```powershell
.venv/Scripts/python -m app.import_legacy
```

A importação preserva as tabelas antigas em `public` e recalcula embeddings no schema `local_ai`. Pode ser repetida: hashes já importados são ignorados.

```powershell
backend/.venv/Scripts/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```

Em outro terminal:

```powershell
npm install
npm run dev
```

Frontend: http://127.0.0.1:5173 • API/Swagger: http://127.0.0.1:8000/docs

## Fluxo implementado

1. React envia cada arquivo por multipart para `POST /api/documents`.
2. API valida PDF/TXT/MD, até 10 MB. TXT/MD devem ser UTF-8. PDFs protegidos, vazios e digitalizados sem texto são rejeitados; OCR não está implementado.
3. Texto dividido por página em trechos de até 1.200 caracteres, com sobreposição de 200, até 500 mil caracteres/300 páginas por arquivo.
4. Ollama executa `nomic-embed-text:v1.5` no computador e gera vetores de 768 dimensões, em lotes de até 16 trechos.
5. Metadados, hash SHA-256, trechos, páginas e vetores são salvos atomicamente. O arquivo binário original não é guardado. Conteúdo idêntico é deduplicado por hash.
6. Lista de documentos persiste após recarregar; exclusão remove documento e seus vetores por cascade.

7. `POST /api/chat` recupera até quatro trechos, monta o contexto e executa `qwen2.5:1.5b` localmente. O React exibe a resposta e fontes expansíveis com os trechos.

O histórico permanece na memória da aba, até recarregar ou escolher Nova conversa. Até oito mensagens recentes são aceitas, e as últimas quatro entram no prompt com tamanho limitado. As últimas duas perguntas ajudam a busca em perguntas de continuação. Não há histórico persistido, streaming nem OCR. A geração pede abstenção sem evidência, mas não há validador automático de fidelidade ou citações. Os trechos mostrados são os recuperados, não uma garantia de que cada afirmação foi sustentada.

## Rotas

- `GET /api/health`: conexão com banco (não verifica modelos).
- `POST /api/chat`: `{"message":"Como está meu sono?","history":[]}`; retorna `answer`, `sources` e modelo quando houver geração.
- `POST /api/documents`: campo multipart `file`, retorna documento indexado (ou existente).
- `GET /api/documents`: documentos persistidos.
- `DELETE /api/documents/{id}`: exclui documento e trechos.
- `POST /api/search`: JSON `{"query":"sono", "limit":5}`; retorna texto, arquivo, página e distância cosseno (menor = mais próximo). Não é confiança clínica.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/search -Method Post -ContentType application/json -Body '{"query":"sono","limit":5}'
```

## Banco e configuração

`compose.yaml` usa PostgreSQL 17 com pgvector, porta 55432 restrita a localhost e volume persistente. Credenciais locais de desenvolvimento estão no Compose e no `.env.example`. `DATABASE_URL` permite apontar para outro PostgreSQL com pgvector instalado. Ao iniciar, a API cria extensão e tabelas; o usuário do banco precisa ter permissão para isso. Não altera tabelas existentes: evolução de schema requer migrações.

Busca exata por cosseno é suficiente para este protótipo; um índice HNSW pode ser adicionado quando houver volume que justifique. Modelo/dimensão são configuráveis no `.env`. O startup recusa um modelo ou dimensão incompatível com o índice existente. Trocar apenas `CHAT_MODEL` não altera os vetores; baixe o modelo escolhido antes. Trocar o modelo de embeddings exige reindexação e, se necessário, migração da coluna. O índice local usa o schema `local_ai`; dados legados em `public` ficam preservados.

Vite encaminha `/api` para localhost:8000. `VITE_API_URL` é opcional para outro endereço de API; ajuste CORS no backend nesse caso. O build estático requer um proxy `/api` ou essa variável no build.

## Testes

```powershell
cd backend
.venv/Scripts/python -m pytest tests -q
# Com PostgreSQL iniciado, incluindo persistência/busca/exclusão:
$env:RUN_DB_TESTS='1'
.venv/Scripts/python -m pytest tests -q
```

Testes usam embeddings simulados, não chamam modelos reais nem comprovam a qualidade semântica do modelo. Para testar upload, busca, chat e MCP com modelos reais, execute `.venv/Scripts/python -m app.smoke_local` na pasta backend; cria e remove seu próprio documento fictício. O teste de banco cria e remove somente seus documentos de teste. Build frontend: `npm run build` na raiz.

Referências: [Ollama embeddings](https://docs.ollama.com/api/embed), [pgvector Python](https://github.com/pgvector/pgvector-python), [FastAPI uploads](https://fastapi.tiangolo.com/tutorial/request-files/).


## Servidor MCP

O backend também oferece MCP via **Streamable HTTP**, no endereço **http://127.0.0.1:8000/mcp/** (inclua a barra final). Inicie com o mesmo comando uvicorn acima; nenhum segundo servidor é necessário. Usa o SDK oficial Python MCP 1.x, fixado no lockfile; a atualização para 2.x requer revisar a API do SDK.

Ferramentas disponíveis:

| Ferramenta | Argumentos | Resultado |
| --- | --- | --- |
| `listar_documentos` | nenhum | Metadados e IDs dos documentos |
| `ler_documento` | `documento_id`, `inicio=0`, `limite=10` | Trechos em ordem, páginas e `next_offset` para paginação |
| `buscar_no_prontuario` | `pergunta`, `limite=5` | Busca vetorial com trechos, nomes de arquivos e páginas |

O limite máximo de leitura/busca é 20 trechos. A busca gera embedding da pergunta no Ollama local; listar/ler não executam modelos. Os resultados são dados para o assistente, não uma resposta clínica pronta. O MCP reutiliza a listagem e busca do REST; upload e exclusão continuam disponíveis na API REST e no frontend.

- Recurso `elo://orientacoes`: instruções de citação e interpretação dos documentos.
- Prompt `preparar_consulta`, argumento `assunto`: roteiro para um assistente consultar fontes e organizar perguntas.

### Conectar um cliente

Em um cliente compatível com MCP Streamable HTTP, cadastre a URL acima como servidor local. O formato da configuração depende do cliente. Para testar com o SDK Python instalado, execute o exemplo abaixo com `backend/.venv/Scripts/python` enquanto a API estiver rodando:

```python
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async def main():
    async with streamablehttp_client('http://127.0.0.1:8000/mcp/') as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print(await session.list_tools())
            print(await session.call_tool('listar_documentos', {}))
            # Requer o modelo de embeddings instalado no Ollama:
            # print(await session.call_tool('buscar_no_prontuario', {'pergunta': 'sono'}))

asyncio.run(main())
```

O endpoint é local, sem autenticação e compartilhado pelo único usuário do protótipo. Proteção de Host/Origin aceita apenas localhost/loopback; isso não substitui autenticação. Não publique com ngrok sem implementar autenticação e isolamento de documentos. Nenhum cliente externo foi configurado automaticamente. O frontend usa o RAG via REST; MCP oferece as mesmas operações a clientes compatíveis. Um cliente MCP externo pode enviar os resultados ao modelo que ele escolher: para manter tudo local, configure também esse cliente para inferência local.

Os testes MCP exercitam initialize, descoberta, ferramentas, validação, recursos, prompts e rejeição de Host externo pelo transporte HTTP, com callbacks simulados e sem chamadas a modelos reais.

Referência: [SDK oficial MCP](https://github.com/modelcontextprotocol/python-sdk), incluindo gerenciamento de lifespan ao montar o servidor em FastAPI.

## Guia de aprendizado

Veja o documento [Fluxo e conceitos de AI Engineering](docs/ai-engineering.md) para acompanhar ingestão, embeddings, pgvector, RAG e MCP no código.

Para conhecer o Qwen escolhido, iniciar o Ollama e experimentar o modelo, consulte o [guia do modelo de linguagem local](docs/modelo-llm-local.md).

Para acompanhar como arquivos e perguntas viram vetores e são comparados, consulte o [guia de embeddings locais](docs/modelo-embeddings-local.md).


## Portabilidade e limites

Para trocar o modelo de embeddings, pare a API, baixe o novo modelo no Ollama, ajuste `EMBEDDING_MODEL` e `EMBEDDING_DIMENSIONS` no `.env` e execute `.venv/Scripts/python -m app.reindex` na pasta `backend`. Reinicie a API ao terminar. O comando recalcula os vetores a partir dos textos salvos e altera a dimensão em uma transação; em caso de falha, o índice anterior é preservado. Ele bloqueia as tabelas durante o processo e mantém os vetores em memória, adequado ao tamanho deste protótipo. Para voltar ao índice anterior após falha, restaure também as configurações anteriores no `.env`.

Os modelos e o Postgres rodam no seu computador. `backend/app/local_models.py` concentra o protocolo do Ollama: para usar outro runtime local, adapte esse módulo. Não há SDK de fornecedor de IA nem credenciais no fluxo. Os pesos dos modelos têm suas próprias licenças; execução local não elimina essas condições. O modelo de 1,5B é uma escolha leve para os cerca de 4 GB disponíveis no Docker, com qualidade inferior a modelos maiores. Avalie especialmente a recuperação em português e as respostas sem evidência antes de confiar nos resultados.

Para parar os serviços: `docker compose stop`; os volumes preservam documentos e modelos. Não use `down -v` se quiser manter os dados.
