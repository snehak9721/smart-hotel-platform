from flask import Flask, request, jsonify
from flask_cors import CORS
from kafka import KafkaConsumer
from pymongo import MongoClient
import json
import os
import threading
import logging
import requests as http_requests
from datetime import datetime

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": "*"}})

@app.after_request
def after_request(response):
    response.headers.add('Access-Control-Allow-Origin', '*')
    response.headers.add('Access-Control-Allow-Headers', 'Content-Type, Authorization')
    response.headers.add('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
    return response

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

RESERVATION_SERVICE_URL = os.environ.get('RESERVATION_SERVICE_URL', 'http://reservation-service:5001')

# MongoDB Setup
try:
    mongo_client = MongoClient(os.environ.get('MONGO_URL', 'mongodb://mongodb:27017/'))
    db = mongo_client['hotel_analytics']
    room_events_collection = db['room_events']
    guest_requests_collection = db['guest_requests']
    logger.info("Connected to MongoDB")
except Exception as e:
    logger.error(f"MongoDB connection failed: {e}")

# Kafka Consumer Background Thread
def start_kafka_consumer():
    logger.info("Starting Kafka consumer...")
    try:
        consumer = KafkaConsumer(
            'room-status-events',
            bootstrap_servers=[os.environ.get('KAFKA_BROKER', 'kafka:9092')],
            value_deserializer=lambda v: json.loads(v.decode('utf-8')),
            auto_offset_reset='earliest',
            group_id='analytics-group'
        )
        logger.info("Kafka consumer listening...")
        for message in consumer:
            event_data = message.value
            event_data['received_at'] = datetime.utcnow().isoformat()
            room_events_collection.insert_one(event_data)
            logger.info(f"Saved event: room {event_data.get('room_id')} → {event_data.get('status')}")
    except Exception as e:
        logger.error(f"Kafka consumer error: {e}")

consumer_thread = threading.Thread(target=start_kafka_consumer, daemon=True)
consumer_thread.start()

def build_room_status():
    """
    Return {room_number: status} merged from two sources:
      1. Reservation service REST API — seeds every known room so rooms that
         have never fired a Kafka event are still counted.
      2. MongoDB Kafka events — the last event per room overrides the REST status
         because it reflects the most recent state transition.
    """
    merged = {}

    # Seed from reservation service so rooms with no events are included.
    try:
        resp = http_requests.get(f"{RESERVATION_SERVICE_URL}/rooms", timeout=3)
        if resp.ok:
            for room in resp.json().get('rooms', []):
                room_number = str(room.get('room_number', ''))
                if room_number:
                    merged[room_number] = room.get('status', 'AVAILABLE')
    except Exception as e:
        logger.warning(f"Could not reach reservation service: {e}")

    # Overlay Kafka event statuses — sort by received_at so the chronologically
    # latest event per room wins, not whichever was inserted last into MongoDB.
    for event in room_events_collection.find({}, {'_id': 0}).sort('received_at', 1):
        room_id = event.get('room_id')
        if room_id:
            merged[str(room_id)] = event.get('status', 'UNKNOWN')

    return merged

@app.route('/health')
def health():
    return jsonify({"status": "analytics service is running"}), 200

@app.route('/analytics/occupancy')
def get_occupancy():
    room_status = build_room_status()
    total     = len(room_status)
    occupied  = sum(1 for s in room_status.values() if s == 'OCCUPIED')
    available = sum(1 for s in room_status.values() if s == 'AVAILABLE')
    dirty     = sum(1 for s in room_status.values() if s == 'DIRTY')
    cleaning  = sum(1 for s in room_status.values() if s == 'CLEANING')
    occupancy_pct = round((occupied / total * 100), 1) if total > 0 else 0

    return jsonify({
        "occupancy_pct": occupancy_pct,
        "occupied": occupied,
        "available": available,
        "dirty": dirty,
        "cleaning": cleaning,
        "total": total,
        "alert": occupancy_pct > 90
    }), 200

@app.route('/requests', methods=['POST'])
def submit_request():
    data = request.get_json()
    if not data or 'room_id' not in data or 'description' not in data:
        return jsonify({"error": "room_id and description are required"}), 400

    new_request = {
        "guest_name": data.get('guest_name', 'Guest'),
        "room_id": data['room_id'],
        "category": data.get('category', 'General'),
        "description": data['description'],
        "status": "PENDING",
        "created_at": datetime.utcnow().isoformat(),
        "resolved_at": None
    }
    result = guest_requests_collection.insert_one(new_request)
    new_request['_id'] = str(result.inserted_id)
    return jsonify({"message": "Request submitted", "request": new_request}), 201

@app.route('/requests/pending')
def get_pending():
    pending = list(guest_requests_collection.find(
        {"status": "PENDING"},
        {'_id': 1, 'guest_name': 1, 'room_id': 1, 'category': 1, 'description': 1, 'created_at': 1}
    ))
    for req in pending:
        req['_id'] = str(req['_id'])
    return jsonify({"requests": pending, "count": len(pending)}), 200

@app.route('/requests/<request_id>/resolve', methods=['PUT'])
def resolve_request(request_id):
    from bson import ObjectId
    try:
        result = guest_requests_collection.update_one(
            {"_id": ObjectId(request_id)},
            {"$set": {"status": "RESOLVED", "resolved_at": datetime.utcnow().isoformat()}}
        )
        if result.matched_count == 0:
            return jsonify({"error": "Request not found"}), 404
        return jsonify({"message": "Request resolved"}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500
# ============================================================
# LOGIN ENDPOINT — needed by the React frontend
# URL: POST http://localhost:5003/auth/login
# Any email ending in @manager.com = Manager role
# Any email ending in @housekeeping.com = Housekeeping role
# Everything else = Front Desk role
# ============================================================
@app.route('/auth/login', methods=['POST'])
def login():
    data = request.get_json()
    email = data.get('email', '')
    password = data.get('password', '')

    if not email or not password:
        return jsonify({"error": "Email and password required"}), 400

    # Determine role based on email
    if email.endswith('@manager.com'):
        role = 'MANAGER'
        name = 'Manager'
    elif email.endswith('@housekeeping.com'):
        role = 'HOUSEKEEPING'
        name = 'Housekeeping Staff'
    else:
        role = 'FRONT_DESK'
        name = 'Front Desk Staff'

    # Return a fake token + user info
    return jsonify({
        "token": "demo-token-12345",
        "user": {
            "name": name,
            "role": role,
            "email": email
        }
    }), 200
import time

# SSE endpoint — streams live occupancy data every 3 seconds
@app.route('/stream/occupancy')
def stream_occupancy():
    def generate():
        while True:
            room_status = build_room_status()
            total     = len(room_status)
            occupied  = sum(1 for s in room_status.values() if s == 'OCCUPIED')
            available = sum(1 for s in room_status.values() if s == 'AVAILABLE')
            dirty     = sum(1 for s in room_status.values() if s == 'DIRTY')
            cleaning  = sum(1 for s in room_status.values() if s == 'CLEANING')
            occupancy_pct = round((occupied / total * 100), 1) if total > 0 else 0

            data = {
                "occupancy_pct": occupancy_pct,
                "occupied": occupied,
                "available": available,
                "dirty": dirty,
                "cleaning": cleaning,
                "total": total,
                "alert": occupancy_pct > 90
            }
            yield f"data: {json.dumps(data)}\n\n"
            time.sleep(3)

    return app.response_class(
        generate(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no'
        }
    )
@app.route('/stream/rooms')
def stream_rooms():
    def generate():
        while True:
            room_status = build_room_status()
            rooms = [
                {"room_id": rn, "room_number": rn, "status": status}
                for rn, status in room_status.items()
            ]
            yield f"data: {json.dumps(rooms)}\n\n"
            time.sleep(3)

    return app.response_class(
        generate(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no'
        }
    )
# Extra routes for nginx compatibility  
@app.route('/requests', methods=['GET'])
def get_all_requests():
    return get_pending()

@app.route('/housekeeping', methods=['GET'])
def get_housekeeping_stats():
    return jsonify({"stats": [], "floors": []}), 200
if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5003, debug=True)