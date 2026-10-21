"""GET /api/help lists every API route from Flask's route table, with methods and docstrings."""
from app import application


def test_api_help_lists_routes_with_docs():
    client = application.test_client()
    resp = client.get('/api/help')
    assert resp.status_code == 200
    body = resp.get_json()

    by_path = {(r['path'], tuple(r['methods'])): r for r in body['routes']}
    assert body['count'] == len(body['routes'])
    assert all(r['path'].startswith('/api') for r in body['routes'])

    jobs = by_path[('/api/jobs', ('GET',))]
    assert 'with_analysis' in jobs['doc']
    assert jobs['summary'] and '\n' not in jobs['summary']
    assert ('/api/recommend/report', ('GET',)) in by_path
    assert ('/api/help', ('GET',)) in by_path


def test_api_root_is_an_alias():
    client = application.test_client()
    assert client.get('/api').get_json() == client.get('/api/help').get_json()
