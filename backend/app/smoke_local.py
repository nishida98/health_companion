"""Real local inference smoke check. Creates and deletes only its synthetic fixture."""
import uuid
from fastapi.testclient import TestClient
from .main import app


def main():
    document_id = None
    with TestClient(app, base_url='http://127.0.0.1') as client:
        try:
            token = str(uuid.uuid4())
            content = f'Registro fictício {token}. Paciente Teste Local. Na consulta, relatou dormir 8 horas por noite. Retorno marcado para 15 de dezembro.'
            response = client.post('/api/documents', files={'file':('smoke-local.txt', content.encode('utf-8'))})
            assert response.status_code == 200, response.text
            document_id = response.json()['id']
            print('Upload e embeddings locais: OK', flush=True)
            response = client.post('/api/search', json={'query':'Quantas horas dorme o Paciente Teste Local?', 'limit':20})
            assert response.status_code == 200, response.text
            assert any(hit['document_id'] == document_id for hit in response.json())
            print('Busca pgvector: OK', flush=True)
            response = client.post('/api/chat', json={'message':'Quantas horas por noite o Paciente Teste Local relatou dormir? Cite a fonte.'})
            assert response.status_code == 200, response.text
            data = response.json()
            assert any(source['document_id'] == document_id for source in data['sources'])
            assert '8' in data['answer'] or 'oito' in data['answer'].lower(), data['answer']
            print('Chat local com fonte: OK', flush=True)
            headers = {'Accept':'application/json, text/event-stream'}
            init = client.post('/mcp/', headers=headers, json={'jsonrpc':'2.0','id':0,'method':'initialize','params':{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'local-smoke','version':'1'}}})
            assert init.status_code == 200 and 'result' in init.json(), init.text
            response = client.post('/mcp/', headers=headers, json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'buscar_no_prontuario','arguments':{'pergunta':'Paciente Teste Local sono','limite':20}}})
            assert response.status_code == 200, response.text
            result = response.json()
            assert 'error' not in result and not result.get('result', {}).get('isError'), result
            assert document_id in response.text
            print('Busca MCP com modelo local: OK', flush=True)
        finally:
            if document_id:
                response = client.delete(f'/api/documents/{document_id}')
                assert response.status_code == 204, response.text
                print('Documento fictício removido: OK', flush=True)


if __name__ == '__main__':
    main()
