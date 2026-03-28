import os
import time
import functools
import decimal
import boto3
from flask import Flask, request, jsonify, redirect
from boto3.dynamodb.conditions import Key
import jwt

app = Flask(__name__)

AWS_REGION = os.environ.get("AWS_REGION", "us-west-2")
DYNAMODB_TABLE = os.environ.get("DYNAMODB_TABLE", "arxiv-papers")
SECRET_KEY = "your-secret-key"

USERS = {
    "admin": "secret",
    "viewer": "readonly"
}

dynamodb = boto3.resource('dynamodb', region_name=AWS_REGION)
table = dynamodb.Table(DYNAMODB_TABLE)

START_TIME = time.time()
stats_data = {
    "total": 0,
    "by_status": {}
}

def convert_decimals(obj):
    if isinstance(obj, list):
        return [convert_decimals(i) for i in obj]
    elif isinstance(obj, dict):
        return {k: convert_decimals(v) for k, v in obj.items()}
    elif isinstance(obj, decimal.Decimal):
        return float(obj) if obj % 1 > 0 else int(obj)
    return obj

def clean_items(items):
    cleaned = []
    for item in items:
        clean_dict = {k: convert_decimals(v) for k, v in item.items() if not k.startswith(('PK', 'SK', 'GSI'))}
        cleaned.append(clean_dict)
    return cleaned

@app.after_request
def track_stats(response):
    status = str(response.status_code)
    stats_data["total"] += 1
    stats_data["by_status"][status] = stats_data["by_status"].get(status, 0) + 1
    return response

def require_auth(f):
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        auth_header = request.headers.get("Authorization")
        if not auth_header or not auth_header.startswith("Bearer "):
            return jsonify({"error": "Missing or invalid Authorization header"}), 401
        
        token = auth_header.split(" ")[1]
        try:
            payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            return jsonify({"error": "Token has expired"}), 401
        except jwt.InvalidTokenError:
            return jsonify({"error": "Invalid token"}), 401
            
        return f(*args, **kwargs)
    return decorated

@app.errorhandler(400)
def bad_request(e):
    return jsonify({"error": "Missing or invalid parameters"}), 400

@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": "Resource not found"}), 404

@app.errorhandler(500)
def server_error(e):
    return jsonify({"error": "Internal server error"}), 500

@app.route("/api/stats", methods=["GET"])
def get_stats():
    uptime = int(time.time() - START_TIME)
    return jsonify({
        "status": "healthy",
        "uptime_seconds": uptime,
        "region": AWS_REGION,
        "table": DYNAMODB_TABLE,
        "requests": stats_data
    })

@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json()
    if not data or "username" not in data or "password" not in data:
        return jsonify({"error": "Missing credentials"}), 400
        
    username = data["username"]
    password = data["password"]
    
    if username in USERS and USERS[username] == password:
        payload = {
            "sub": username,
            "iat": int(time.time()),
            "exp": int(time.time()) + 3600,
            "role": "admin"
        }
        token = jwt.encode(payload, SECRET_KEY, algorithm="HS256")
        return jsonify({"token": token, "expires_in": 3600}), 200
        
    return jsonify({"error": "Invalid credentials"}), 401

@app.route("/api/papers/<arxiv_id>/arxiv", methods=["GET"])
def redirect_to_arxiv(arxiv_id):
    response = table.query(
        IndexName='PaperIdIndex',
        KeyConditionExpression=Key('GSI3PK').eq(f"PAPER#{arxiv_id}")
    )
    if not response.get('Items'):
        return jsonify({"error": "Paper not found", "arxiv_id": arxiv_id}), 404
        
    return redirect(f"https://arxiv.org/abs/{arxiv_id}", code=302)

@app.route("/api/papers", methods=["GET"])
@require_auth
def get_recent_papers():
    category = request.args.get("category")
    if not category:
        return jsonify({"error": "Missing parameter: category"}), 400
        
    try:
        limit = int(request.args.get("limit", 20))
    except ValueError:
        return jsonify({"error": "Invalid limit parameter"}), 400

    response = table.query(
        KeyConditionExpression=Key('PK').eq(f"CATEGORY#{category}"),
        ScanIndexForward=False,
        Limit=limit
    )
    papers = clean_items(response.get('Items', []))
    return jsonify({
        "category": category,
        "papers": papers,
        "count": len(papers)
    })

@app.route("/api/papers/<arxiv_id>", methods=["GET"])
@require_auth
def get_paper_by_id(arxiv_id):
    response = table.query(
        IndexName='PaperIdIndex',
        KeyConditionExpression=Key('GSI3PK').eq(f"PAPER#{arxiv_id}")
    )
    items = response.get('Items', [])
    if not items:
        return jsonify({"error": "Paper not found", "arxiv_id": arxiv_id}), 404
        
    paper = clean_items(items)[0]
    return jsonify(paper)

@app.route("/api/papers/author/<author_name>", methods=["GET"])
@require_auth
def get_papers_by_author(author_name):
    response = table.query(
        IndexName='AuthorIndex',
        KeyConditionExpression=Key('GSI1PK').eq(f"AUTHOR#{author_name}")
    )
    papers = clean_items(response.get('Items', []))
    return jsonify({
        "author": author_name,
        "papers": papers,
        "count": len(papers)
    })

@app.route("/api/papers/search", methods=["GET"])
@require_auth
def search_papers_daterange():
    category = request.args.get("category")
    start_date = request.args.get("start")
    end_date = request.args.get("end")
    
    if not all([category, start_date, end_date]):
        return jsonify({"error": "Missing parameters. Required: category, start, end"}), 400
        
    response = table.query(
        KeyConditionExpression=Key('PK').eq(f"CATEGORY#{category}") & 
                               Key('SK').between(start_date, end_date + "T23:59:59Z")
    )
    papers = clean_items(response.get('Items', []))
    return jsonify({
        "category": category,
        "start": start_date,
        "end": end_date,
        "papers": papers,
        "count": len(papers)
    })

@app.route("/api/papers/keyword/<keyword>", methods=["GET"])
@require_auth
def get_papers_by_keyword(keyword):
    try:
        limit = int(request.args.get("limit", 20))
    except ValueError:
        return jsonify({"error": "Invalid limit parameter"}), 400
        
    response = table.query(
        IndexName='KeywordIndex',
        KeyConditionExpression=Key('GSI2PK').eq(f"KEYWORD#{keyword}"),
        ScanIndexForward=False,
        Limit=limit
    )
    papers = clean_items(response.get('Items', []))
    return jsonify({
        "keyword": keyword,
        "papers": papers,
        "count": len(papers)
    })

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=True)