"""Phase 13.5: Flask static analysis tests."""

from app.services.static_analysis_service import StaticAnalysisService


def test_flask_rules_positive_blueprints_and_aliases() -> None:
    svc = StaticAnalysisService()

    src = (
        "from flask import Flask as FlApp, Blueprint as BP, request as req\n"
        "app = FlApp(__name__)\n"
        "bp = BP('api', __name__)\n"
        "bad_top = req.args.get('x')\n"
        "@bp.route('/users', methods=['GET'])\n"
        "def list_users_a():\n"
        "    x = 1\n"
        "@bp.get('/users')\n"
        "def list_users_b():\n"
        "    return {'users': []}\n"
        "@app.errorhandler(404)\n"
        "def on_404():\n"
        "    return 'missing', 404\n"
        "app.run(debug=True)\n"
    )
    findings, parse_failed = svc.analyze_file("Python", src)
    assert parse_failed is False
    rules = [f.rule_id for f in findings]
    assert rules.count("FLASK001") == 1
    assert rules.count("FLASK002") == 1
    assert rules.count("FLASK003") == 1
    assert rules.count("FLASK004") == 1
    assert rules.count("FLASK005") == 1


def test_flask_valid_patterns_negative() -> None:
    svc = StaticAnalysisService()

    clean = (
        "from flask import Flask, Blueprint, request\n"
        "app = Flask(__name__)\n"
        "bp = Blueprint('api', __name__)\n"
        "with app.test_request_context('/?q=1'):\n"
        "    _ = request.args.get('q')\n"
        "@bp.get('/items')\n"
        "def get_items():\n"
        "    return {'items': []}\n"
        "@bp.post('/items')\n"
        "def create_item():\n"
        "    return {'created': True}, 201\n"
        "@app.errorhandler(404)\n"
        "def not_found(err):\n"
        "    return {'error': str(err)}, 404\n"
    )
    findings, parse_failed = svc.analyze_file("Python", clean)
    assert parse_failed is False
    assert [f for f in findings if f.rule_id and f.rule_id.startswith("FLASK")] == []
