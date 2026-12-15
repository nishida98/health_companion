# Modelo de linguagem local no Elo

O Elo usa o **Qwen2.5 1.5B**, executado localmente pelo Ollama, para gerar respostas a partir de trechos dos documentos enviados. Este guia explica o modelo, sua configuração e três formas de experimentá-lo: pela interface, pela API do Elo e diretamente no Ollama.

## O modelo escolhido

Um modelo de linguagem (*LLM*) recebe texto e gera uma sequência de tokens como resposta. Ele pode resumir e organizar informações, mas não consulta seus documentos sozinho e pode produzir afirmações incorretas. No Elo, o backend recupera trechos antes de chamar o modelo e pede que ele responda com fontes: essa combinação é chamada de RAG.

| Característica | Configuração escolhida |
| --- | --- |
| Modelo de chat | `qwen2.5:1.5b` |
| Família | Qwen2.5, da equipe Qwen/Alibaba Cloud |
| Parâmetros | Aproximadamente 1,54 bilhão |
| Pacote no Ollama | Quantização `Q4_K_M`, aproximadamente 986 MB em disco |
| Idiomas | A família inclui suporte a português |
| Licença desta variante | Apache 2.0; consulte os termos na página do modelo |

A quantização reduz a precisão usada para armazenar os pesos e, com isso, o tamanho e o consumo de memória, podendo afetar a qualidade. O espaço em disco informado é o tamanho do pacote de pesos; a memória necessária para execução inclui runtime e contexto e varia conforme a máquina. Veja os detalhes e a licença na [página da variante no Ollama](https://ollama.com/library/qwen2.5:1.5b).

Esta variante foi escolhida para experimentar localmente em uma máquina com recursos limitados. Na validação anterior, o Docker tinha cerca de 4 GB disponíveis e a inferência ocorreu em CPU. O modelo é pequeno e pode interpretar fontes incorretamente, criar informações ou não seguir as instruções. Avalie suas respostas e use documentos fictícios neste protótipo.

### LLM e modelo de embeddings

O Elo usa dois modelos, com funções diferentes:

- **`qwen2.5:1.5b`** gera a resposta em linguagem natural.
- **`nomic-embed-text:v1.5`** transforma os textos dos documentos e das perguntas em vetores para a busca semântica no pgvector.

O segundo modelo não é o chatbot. Trocar somente o modelo de chat não exige recalcular os vetores; trocar o modelo de embeddings exige reindexar os documentos.

## Como o Elo usa o modelo

```mermaid
flowchart LR
    A[Pergunta no React] --> B[POST /api/chat]
    B --> C[Embedding da pergunta]
    C --> D[Busca de até quatro trechos no pgvector]
    D --> E[Instruções, fontes e histórico recente]
    E --> F[Qwen no Ollama local]
    F --> G[Resposta e trechos consultados]
```

O código principal está em `backend/app/chat.py`: `answer_question` monta o contexto, solicita citações numeradas e chama o modelo. `backend/app/local_models.py` faz a chamada HTTP ao Ollama; `backend/app/config.py` define o nome do modelo. As instruções compartilhadas com o MCP estão em `backend/app/mcp_server.py`.

O backend configura `temperature=0`, contexto de `8192` tokens, até `512` tokens gerados e resposta sem streaming. `keep_alive=0` solicita a liberação do modelo após a chamada para reduzir o uso contínuo de memória, aumentando a espera quando ele precisa ser carregado novamente. O histórico da conversa fica apenas na memória da aba; até quatro mensagens recentes, truncadas, são enviadas ao modelo.

Se não houver documentos, o backend orienta a adicioná-los sem chamar o modelo de chat. Se houver documentos, os trechos mais próximos são enviados mesmo quando podem ser irrelevantes. O modelo recebe instruções para reconhecer falta de evidência, mas as citações e a fidelidade não são verificadas automaticamente.

## Preparar e executar localmente

Os comandos abaixo usam **PowerShell na raiz do repositório**. É necessário ter Docker Desktop, Python e Node.js instalados. A primeira preparação precisa de internet para obter imagens, dependências e modelos. Depois de baixados, a inferência e os dados ficam locais.

1. Inicie Docker Desktop e execute:

   ```powershell
   docker compose up -d db ollama
   docker compose exec ollama ollama pull nomic-embed-text:v1.5
   docker compose exec ollama ollama pull qwen2.5:1.5b
   ```

2. Prepare o backend. Se `backend/.venv` já existir, não é necessário recriá-lo:

   ```powershell
   python -m venv backend/.venv
   backend/.venv/Scripts/python -m pip install -r backend/requirements.txt
   if (!(Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
   backend/.venv/Scripts/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
   ```

3. Em outro terminal, na raiz, inicie o frontend:

   ```powershell
   npm install
   npm run dev
   ```

4. Abra [http://127.0.0.1:5173](http://127.0.0.1:5173). A documentação interativa da API fica em [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

O Compose publica Ollama e banco apenas em localhost, mantém os pesos no volume `ollama_data` e define `OLLAMA_NO_CLOUD=1`. O adaptador do Elo restringe o endereço de inferência a loopback. Nenhuma chave de API de IA é necessária. Um cliente MCP externo tem configuração própria: para manter suas consultas locais, ele também deve usar um modelo local.

Para parar, encerre os terminais de frontend e backend e execute `docker compose stop`. Os volumes permanecem preservados. Não use `docker compose down -v` se quiser manter os documentos e modelos baixados.

## Usar no navegador

1. Crie um arquivo `consulta-ficticia.txt` com o conteúdo de exemplo:

   ```text
   Registro fictício de consulta: a pessoa relatou dormir oito horas por noite.
   ```

2. Na interface, adicione o arquivo e aguarde o término da indexação.
3. Pergunte: **“Quantas horas de sono foram registradas?”**
4. Abra os trechos consultados mostrados abaixo da resposta e compare-os com o que o modelo escreveu.

PDF, TXT e MD são aceitos; PDFs precisam ter texto extraível. O Elo ajuda a organizar informações e não substitui avaliação médica. A resposta gerada e suas citações precisam ser conferidas nas fontes.

## Usar a API do Elo

Com a aplicação iniciada e o documento fictício já indexado, envie uma pergunta em PowerShell:

```powershell
$corpo = @{
    message = 'Quantas horas de sono foram registradas?'
    history = @()
} | ConvertTo-Json -Depth 5

$resultado = Invoke-RestMethod 'http://127.0.0.1:8000/api/chat' `
    -Method Post -ContentType 'application/json; charset=utf-8' `
    -Body ([System.Text.Encoding]::UTF8.GetBytes($corpo))

$resultado.answer
$resultado.sources | Format-List citation, name, page, position, content, distance
```

`answer` contém o texto gerado. `sources` contém os trechos recuperados, com arquivo, página quando houver, posição e distância vetorial. Os números das citações são fornecidos ao modelo, mas podem não aparecer corretamente na resposta. A distância é uma medida de proximidade entre vetores, não uma certeza médica. Quando há geração, a resposta inclui também `model`.

É possível enviar `history` com até oito objetos, cada um com `role` igual a `user` ou `assistant` e `content` com a mensagem. A aplicação usa parte desse histórico na busca e na geração; ele não é salvo no banco.

## Experimentar o modelo diretamente

Para uma conversa interativa sem passar pelo Elo:

```powershell
docker compose exec ollama ollama run qwen2.5:1.5b
```

Faça uma pergunta e use `/bye` para sair. Essa chamada acessa somente o modelo: ela não consulta os documentos, não usa pgvector e não aplica automaticamente as instruções de RAG do Elo.

Também é possível chamar a [API de chat do Ollama](https://docs.ollama.com/api/chat) diretamente:

```powershell
$corpo = @{
    model = 'qwen2.5:1.5b'
    stream = $false
    messages = @(@{ role = 'user'; content = 'Explique o que é um LLM em duas frases.' })
} | ConvertTo-Json -Depth 5

$resposta = Invoke-RestMethod 'http://127.0.0.1:11434/api/chat' `
    -Method Post -ContentType 'application/json; charset=utf-8' `
    -Body ([System.Text.Encoding]::UTF8.GetBytes($corpo))
$resposta.message.content
```

## Trocar o modelo de chat

1. Escolha um modelo compatível com Ollama que caiba nos recursos disponíveis e confira sua licença.
2. Baixe-o com `docker compose exec ollama ollama pull NOME_DO_MODELO`.
3. Edite `backend/.env` e altere `CHAT_MODEL=NOME_DO_MODELO`.
4. Reinicie o backend e teste a qualidade das respostas com documentos fictícios.

A troca de `CHAT_MODEL` mantém os embeddings existentes. Para trocar o modelo de embeddings, siga o procedimento de reindexação descrito no [README](../README.md#portabilidade-e-limites). A aplicação depende do protocolo HTTP do Ollama; usar outro runtime requer adaptar `backend/app/local_models.py`.

## Verificação e problemas comuns

```powershell
docker compose ps
docker compose exec ollama ollama list
docker compose logs --tail 30 ollama
```

- **Modelo não encontrado:** confira o nome em `backend/.env` e execute o `ollama pull` correspondente.
- **Erro de conexão:** confirme que Docker Desktop, os containers e o backend estão iniciados. `GET /api/health` verifica apenas o banco, não o Ollama.
- **Resposta lenta ou falta de memória:** a inferência pode rodar em CPU e recarrega os pesos após as chamadas. Feche aplicações que consumam memória ou escolha um modelo menor. A necessidade de RAM depende do modelo e do contexto.
- **Nenhuma fonte ou informação incorreta:** confirme que o documento terminou de indexar e contém texto extraível. Revise os trechos; a busca e o modelo podem falhar mesmo com o arquivo presente.

Para testar o fluxo integrado com um documento fictício, na pasta `backend`, execute `.venv/Scripts/python -m app.smoke_local`. O teste cria e remove seu próprio documento e usa banco e modelos locais reais. Para entender cada etapa do pipeline, consulte [Fluxo e conceitos de AI Engineering](ai-engineering.md).
