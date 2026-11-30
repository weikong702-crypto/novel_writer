from flask import Blueprint


ai_bp = Blueprint('ai', __name__, url_prefix='/api/ai')
novel_bp = Blueprint('novel', __name__, url_prefix='/api/novels')
volume_bp = Blueprint('volume', __name__, url_prefix='/api/volumes')
chapter_bp = Blueprint('chapter', __name__, url_prefix='/api/chapters')
pipeline_bp = Blueprint('pipeline', __name__, url_prefix='/api/pipeline')
character_bp = Blueprint('character', __name__, url_prefix='/api/characters')
foreshadow_bp = Blueprint('foreshadow', __name__, url_prefix='/api/foreshadows')
remote_api_bp = Blueprint('remote_api', __name__, url_prefix='/api/remote_api_configs')
skill_bp = Blueprint('skill', __name__, url_prefix='/api/skills')


from . import ai_routes
from . import novel_routes
from . import volume_routes
from . import chapter_routes
from . import pipeline_routes
from . import character_routes
from . import foreshadow_routes
from . import remote_api_routes
from . import skill_routes


def register_blueprints(app):
    app.register_blueprint(ai_bp)
    app.register_blueprint(novel_bp)
    app.register_blueprint(volume_bp)
    app.register_blueprint(chapter_bp)
    app.register_blueprint(pipeline_bp)
    app.register_blueprint(character_bp)
    app.register_blueprint(foreshadow_bp)
    app.register_blueprint(remote_api_bp)
    app.register_blueprint(skill_bp)