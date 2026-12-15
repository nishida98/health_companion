# Embeddings locais para documentos e perguntas

O Elo usa o modelo **`nomic-embed-text:v1.5`**, executado pelo Ollama no computador, para transformar trechos de documentos e perguntas em vetores numéricos. O PostgreSQL com pgvector compara esses vetores para encontrar trechos relacionados a uma pergunta. Este guia acompanha os dois caminhos no código e mostra como testá-los.

## O que é um embedding?

Um embedding é uma lista de números que representa uma entrada para que ela possa ser comparada com outras entradas no mesmo espaço vetorial. Neste projeto, cada vetor tem **768 dimensões**. A ideia é aproximar textos semanticamente relacionados, mesmo quando usam palavras diferentes. Isso é uma propriedade a avaliar com exemplos, não uma garantia de que o resultado contém a resposta.

O vetor não é a resposta do chat nem uma cópia legível do documento. O texto dos trechos é armazenado separadamente para que possa ser recuperado e exibido. Gerar embeddings é **inferência** com um modelo existente: o projeto não treina o modelo ao receber um arquivo.

O modelo de embeddings e o modelo de chat têm papéis diferentes:

| Modelo | Função |
| --- | --- |
| `nomic-embed-text:v1.5` | Produz os vetores usados na busca dos documentos e perguntas. |
| `qwen2.5:1.5b` | Gera uma resposta em linguagem natural a partir da pergunta e dos trechos recuperados. |

## Fluxo de um arquivo

```mermaid
flowchart LR
    A[PDF, TXT ou MD] --> B[Extrair texto]
    B --> C[Dividir em trechos]
    C --> D[Gerar vetor para cada trecho no Ollama]
    D --> E[Salvar texto, metadados e vetores no pgvector]
```

1. O React envia o arquivo para `POST /api/documents`, implementado por `upload` em `backend/app/main.py`.
2. `ingest`, no mesmo arquivo, calcula um hash SHA-256 dos bytes. Se já existir um documento com esse hash, retorna o registro existente sem gerar embeddings novamente. Arquivos diferentes com o mesmo texto podem ter hashes diferentes.
3. `extract_chunks`, em `backend/app/ingestion.py`, valida e extrai o texto. O limite é 10 MB, 500 mil caracteres extraídos e, para PDF, 300 páginas. TXT e MD devem usar UTF-8; PDFs digitalizados sem texto extraível precisam de OCR, que ainda não foi implementado.
4. A função divide o texto em trechos de até **1.200 caracteres**, com avanço de 1.000 e sobreposição de até 200 caracteres. Para PDF, os trechos respeitam a separação por página. Caracteres não são tokens; os limites não são equivalentes.
5. `embed`, em `backend/app/embeddings.py`, envia os textos em lotes sequenciais de até 16 para `POST /api/embed` no Ollama. Ele confere quantidade, dimensão e validade numérica dos vetores.
6. `ingest` grava documento, texto, posição, página e vetores em uma transação. O arquivo binário original não é salvo; os textos dos trechos e os metadados são persistidos no schema `local_ai`.

Exemplo ilustrativo, com valores inventados e reduzidos para facilitar a leitura:

```text
Trecho: "Pessoa relata dormir oito horas."
Vetor:  [0.12, -0.04, 0.31, ...]  # no Elo são 768 números
```

Dois uploads iguais simultâneos ainda podem gerar embeddings duas vezes antes de a restrição única do banco impedir registros duplicados.

## Fluxo de uma pergunta

```mermaid
flowchart LR
    Q[Pergunta] --> E[Mesmo modelo de embeddings]
    E --> V[Vetor da pergunta]
    V --> P[Distância cosseno no pgvector]
    P --> T[Trechos mais próximos com fontes]
    T --> C[Chat recebe os trechos como contexto]
```

`search`, em `backend/app/main.py`, recebe uma pergunta por `POST /api/search`, chama a mesma função `embed` e compara o vetor gerado com os vetores armazenados:

```python
distance = Chunk.embedding.cosine_distance(vector)
```

A consulta ordena pela distância cosseno crescente e devolve os primeiros resultados. O limite padrão da API de busca é 5, com máximo de 20. No chat, `answer_question`, em `backend/app/chat.py`, pede até **quatro** trechos; as últimas duas perguntas anteriores podem ser adicionadas à consulta para ajudar em continuações. A ferramenta MCP `buscar_no_prontuario` reutiliza a mesma busca.

**Distância menor indica maior proximidade entre vetores, não confiança clínica.** A busca não aplica limiar de relevância: quando há documentos, pode devolver trechos pouco relacionados. Não há busca híbrida, reranking nem índice vetorial aproximado. O chat então envia os trechos ao Qwen, que tenta responder com citações; a aplicação não valida automaticamente se cada afirmação é sustentada por sua fonte.

## Configuração e execução local

Os padrões estão em `backend/app/config.py` e podem ser alterados em `backend/.env`:

```dotenv
OLLAMA_URL=http://127.0.0.1:11434
EMBEDDING_MODEL=nomic-embed-text:v1.5
EMBEDDING_DIMENSIONS=768
```

O mesmo nome e dimensão devem ser usados na indexação e na busca: vetores de modelos diferentes não devem ser comparados como se compartilhassem o mesmo espaço, mesmo que tenham a mesma dimensão. A inicialização verifica o modelo salvo nos documentos e a dimensão da coluna. O caminho HTTP fica em `backend/app/local_models.py`, que aceita apenas endereço de loopback e ignora proxies do ambiente. O Compose desativa os recursos de nuvem do Ollama.

Com Docker Desktop iniciado, execute na raiz do repositório:

```powershell
docker compose up -d db ollama
docker compose exec ollama ollama pull nomic-embed-text:v1.5
docker compose exec ollama ollama list
```

O primeiro download requer internet; depois que imagem e modelo estiverem disponíveis, os embeddings podem ser gerados localmente. Os pesos ficam no volume `ollama_data`, e os documentos e vetores no volume `health_data`. Para executar a API e o frontend, siga os comandos do [README](../README.md#iniciar-powershell-na-raiz).

Cada lote usa `truncate=False`, pedindo ao Ollama que retorne erro se a entrada exceder a janela suportada, em vez de cortá-la silenciosamente. O código pede `keep_alive=0` para descarregar o modelo após a chamada: isso reduz sua permanência em memória, mas pode aumentar o tempo, inclusive entre lotes.

## Experimento com arquivo e busca

1. Inicie os serviços, o backend e o frontend conforme o README.
2. Crie um arquivo TXT **fictício** em UTF-8 com o texto:

   ```text
   Registro fictício: a pessoa relatou dormir oito horas por noite na última consulta.
   ```

3. Adicione o arquivo na interface e aguarde a indexação. Em seguida, execute no PowerShell:

   ```powershell
   $corpo = @{ query = 'Quantas horas a pessoa dorme?'; limit = 3 } | ConvertTo-Json
   $resultado = Invoke-RestMethod 'http://127.0.0.1:8000/api/search' `
       -Method Post -ContentType 'application/json; charset=utf-8' `
       -Body ([System.Text.Encoding]::UTF8.GetBytes($corpo))
   $resultado | Format-List name, page, position, content, distance
   ```

4. Verifique se o texto esperado aparece em `content`. A ordem e a distância dependem dos outros documentos indexados. `page` é nulo para TXT e MD; `position` começa em zero.

Essa rota retorna **trechos**, sem gerar resposta com o LLM. Para testar a geração após a busca, faça a pergunta no chat ou use `POST /api/chat`, conforme o [guia do modelo de linguagem](modelo-llm-local.md#usar-a-api-do-elo). Para remover o documento de teste, use o botão de exclusão na interface; a exclusão também remove seus trechos e vetores.

## Experimentar o modelo diretamente

Com o Ollama iniciado e o modelo baixado, chame a API local para observar o vetor de uma frase:

```powershell
$corpo = @{
    model = 'nomic-embed-text:v1.5'
    input = @('A pessoa dormiu oito horas.')
    truncate = $false
} | ConvertTo-Json -Depth 5

$resposta = Invoke-RestMethod 'http://127.0.0.1:11434/api/embed' `
    -Method Post -ContentType 'application/json; charset=utf-8' `
    -Body ([System.Text.Encoding]::UTF8.GetBytes($corpo))

$resposta.embeddings[0].Count
$resposta.embeddings[0] | Select-Object -First 5
```

O primeiro comando de inspeção deve mostrar `768`; o segundo mostra apenas os cinco primeiros componentes. Esta chamada não grava nada no PostgreSQL nem executa a busca da aplicação. O Elo envia o texto dos trechos e da pergunta diretamente ao modelo, sem acrescentar prefixos específicos de tarefa.

## Trocar o modelo e reindexar

Trocar apenas `CHAT_MODEL` não altera os vetores. Para trocar o **modelo de embeddings**, pare a API, baixe o novo modelo no Ollama, ajuste `EMBEDDING_MODEL` e `EMBEDDING_DIMENSIONS` no `backend/.env` e execute, na pasta `backend`:

```powershell
.venv/Scripts/python -m app.reindex
```

Depois reinicie a API. `backend/app/reindex.py` recalcula os vetores a partir dos textos salvos e altera a coluna e os metadados em uma transação. O processo bloqueia as tabelas e mantém os vetores em memória. Se falhar, o índice anterior fica preservado; restaure também a configuração anterior antes de iniciar a API. Para trazer documentos da versão antiga em `public`, existe o comando separado `python -m app.import_legacy`, descrito no README.

## Onde acompanhar no código

| Arquivo | O que observar |
| --- | --- |
| `backend/app/config.py` | Nome do modelo, dimensão e endereço local do Ollama. |
| `backend/app/ingestion.py` | Validação, extração de texto e divisão em trechos. |
| `backend/app/embeddings.py` | Lotes, chamada ao modelo e validação dos vetores. |
| `backend/app/local_models.py` | Chamada HTTP local e tratamento de erros. |
| `backend/app/main.py` | Upload, deduplicação, persistência e busca por distância cosseno. |
| `backend/app/db.py` | Entidades `Document` e `Chunk` e coluna `Vector`. |
| `backend/app/chat.py` e `backend/app/mcp_server.py` | Uso da busca pelo chat e sua exposição via MCP. |
| `backend/app/reindex.py` | Reprocessamento dos vetores ao trocar o modelo. |

Os testes automatizados usam vetores simulados em vários cenários. Para testar upload, embeddings, busca, chat e MCP com os modelos locais reais, execute `.venv/Scripts/python -m app.smoke_local` na pasta `backend`; ele cria e remove um documento fictício. Esse teste verifica a integração em um cenário, não a qualidade semântica geral do modelo.

Referências: [modelo nomic-embed-text no Ollama](https://ollama.com/library/nomic-embed-text) e [API de embeddings do Ollama](https://docs.ollama.com/api/embed).
