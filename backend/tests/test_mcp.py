from contextlib import asynccontextmanager
from unittest.mock import Mock
from uuid import uuid4
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from app.mcp_server import create_mcp


def test_mcp_protocol_and_validation():
    listing = Mock(return_value=[{'id':'example','name':'consulta.txt'}])
    searching = Mock(return_value=[{'content':'Sono melhorou', 'name':'consulta.txt', 'page':None}])
    reading = Mock(return_value={'chunks':[], 'next_offset':None})
    server = create_mcp(listing, searching, reading)
    @asynccontextmanager
    async def lifespan(app):
        async with server.session_manager.run():
            yield
    app = FastAPI(lifespan=lifespan)
    app.mount('/mcp', server.streamable_http_app())
    with TestClient(app, base_url='http://127.0.0.1') as client:
        def rpc(method, params=None):
            response = client.post('/mcp/', headers={'Accept':'application/json, text/event-stream'}, json={
                'jsonrpc':'2.0', 'id':1, 'method':method, 'params':params or {}})
            assert response.status_code == 200, response.text
            return response.json()['result']
        init = rpc('initialize', {'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'test','version':'1'}})
        assert {'tools','resources','prompts'} <= init['capabilities'].keys()
        tools = rpc('tools/list')['tools']
        assert {t['name'] for t in tools} == {'listar_documentos','buscar_no_prontuario','ler_documento'}
        assert all(t['annotations']['readOnlyHint'] for t in tools)
        assert not rpc('tools/call', {'name':'listar_documentos'})['isError']
        listing.assert_called_once()
        result = rpc('tools/call', {'name':'buscar_no_prontuario','arguments':{'pergunta':'sono','limite':3}})
        assert not result['isError'] and 'Sono melhorou' in str(result)
        searching.assert_called_once_with('sono',3)
        for args in [{'pergunta':' '},{'pergunta':'sono','limite':21}]:
            assert rpc('tools/call', {'name':'buscar_no_prontuario','arguments':args})['isError']
        assert searching.call_count == 1
        identifier = str(uuid4())
        assert not rpc('tools/call', {'name':'ler_documento','arguments':{'documento_id':identifier,'inicio':10}})['isError']
        reading.assert_called_once_with(identifier,10,10)
        assert rpc('tools/call', {'name':'ler_documento','arguments':{'documento_id':'invalid'}})['isError']
        listing.side_effect = SQLAlchemyError('password=secret')
        failure = rpc('tools/call', {'name':'listar_documentos'})
        assert failure['isError'] and 'secret' not in str(failure)
        assert rpc('resources/list')['resources'][0]['uri'] == 'elo://orientacoes'
        assert 'Cite' in str(rpc('resources/read', {'uri':'elo://orientacoes'}))
        assert rpc('prompts/list')['prompts'][0]['name'] == 'preparar_consulta'
        assert 'sono' in str(rpc('prompts/get', {'name':'preparar_consulta','arguments':{'assunto':'sono'}}))
        bad = client.post('/mcp/', headers={'host':'evil.example','Accept':'application/json, text/event-stream'}, json={'jsonrpc':'2.0','id':1,'method':'tools/list'})
        assert bad.status_code == 421
