import os

import inspect

from flask import Flask, jsonify, send_file

# Initialize database on import
from utils.backend.database import init_database

# Absolute path to this file's directory so the app serves the right files
# regardless of the current working directory (e.g. when run from a git worktree).
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_HTML = os.path.join(BASE_DIR, 'utils/frontend/templates/index.html')
LABS_DIR = os.path.join(BASE_DIR, 'utils/frontend/templates/labs')

from utils.backend.routes.config_routes import config_bp
from utils.backend.routes.scrape_routes import scrape_bp
from utils.backend.routes.job_routes import job_bp
from utils.backend.routes.llm_routes import llm_bp
from utils.backend.routes.options_routes import options_bp
from utils.backend.routes.profile_routes import profile_bp
from utils.backend.routes.recommend_routes import recommend_bp
from utils.backend.routes.documents_routes import documents_bp
from utils.backend.routes.document_generation_routes import generation_bp
from utils.backend.routes.guidance_routes import guidance_bp
from utils.backend.routes.workspace_routes import workspace_bp

application = Flask(__name__, static_folder='utils/frontend/static', template_folder='utils/frontend/templates')
application.register_blueprint(config_bp)
application.register_blueprint(scrape_bp)
application.register_blueprint(job_bp)
application.register_blueprint(llm_bp)
application.register_blueprint(options_bp)
application.register_blueprint(profile_bp)
application.register_blueprint(recommend_bp)
application.register_blueprint(documents_bp)
application.register_blueprint(generation_bp)
application.register_blueprint(guidance_bp)
application.register_blueprint(workspace_bp)

# Initialize database tables
init_database()

# Initialize Logger
from utils.LocalLLM.utils.logger import LoggerWrapper
LoggerWrapper()

@application.route('/')
def index():
    return send_file(INDEX_HTML)

@application.route('/labs/sample')
def labs_sample():
    """Job Card Lab: a read-only design sandbox that renders the active workspace's jobs in candidate card layouts."""
    return send_file(os.path.join(LABS_DIR, 'sample.html'))

@application.route('/api')
@application.route('/api/help')
def api_help():
    """List every API route with its methods and docstring, built from Flask's own route table.

    Meant for agents and scripts that only know the port: start here, then call what you need.
    GET routes are read-only; POST/PATCH/PUT/DELETE routes change data or config.
    """
    routes = []
    for rule in application.url_map.iter_rules():
        if not rule.rule.startswith('/api'):
            continue
        doc = inspect.getdoc(application.view_functions[rule.endpoint]) or ''
        routes.append({
            'path': rule.rule,
            'methods': sorted(rule.methods - {'HEAD', 'OPTIONS'}),
            'summary': doc.split('\n\n', 1)[0].replace('\n', ' '),
            'doc': doc,
        })
    routes.sort(key=lambda r: (r['path'], r['methods']))
    return jsonify({
        'note': ('GET routes are read-only. POST, PATCH, PUT and DELETE routes change jobs, '
                 'profiles or shared config. Start with GET /api/recommend/report (ranked, '
                 'analyzed jobs) or GET /api/jobs?with_analysis=1 (the whole feed).'),
        'count': len(routes),
        'routes': routes,
    })

if __name__ == '__main__':
    # PORT env override lets the dev server run alongside other instances
    # (e.g. a worktree preview next to the main checkout). Default 13374.
    # FLASK_DEBUG=0 disables the debugger/auto-reloader — used by the systemd
    # service, where the reloader's forking would fight the service supervisor.
    debug = os.environ.get('FLASK_DEBUG', '1') != '0'
    application.run(debug=debug, port=int(os.environ.get('PORT', 13374)))