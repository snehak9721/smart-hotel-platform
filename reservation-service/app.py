# ============================================================
# RESERVATION SERVICE — app.py
# What this file does:
#   - Manages hotel rooms (add rooms, see available rooms)
#   - Manages guest reservations (book, check-in, check-out)
#   - Publishes a Kafka event every time a room status changes
#     so the Analytics Service can track everything
# ============================================================

from flask import Flask, request, jsonify
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy     # Lets us talk to PostgreSQL easily
from kafka import KafkaProducer
from kafka import KafkaConsumer
import json
import os
import logging
import threading
from datetime import datetime

# ----- App Setup -----
app = Flask(__name__)
CORS(app)  # Allows React frontend to call this service without errors

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ----- PostgreSQL Setup -----
# SQLAlchemy reads the DATABASE_URL from the environment (set in docker-compose)
# Format: postgresql://username:password@host:port/database_name
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
    'DATABASE_URL',
    'postgresql://hotel_user:hotel_pass@localhost:5432/hotel_db'
)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# ----- Database Models -----
# A "Model" is just a Python class that maps to a database table.
# SQLAlchemy will create the table for us automatically.

class Room(db.Model):
    __tablename__ = 'rooms'

    id = db.Column(db.Integer, primary_key=True)
    room_number = db.Column(db.String(10), unique=True, nullable=False)
    floor = db.Column(db.Integer, nullable=False)
    type = db.Column(db.String(20), nullable=False)      # SINGLE, DOUBLE, SUITE
    status = db.Column(db.String(20), default='AVAILABLE')  # AVAILABLE, RESERVED, OCCUPIED, DIRTY
    price_per_night = db.Column(db.Float, default=100.0)

    def to_dict(self):
        # Converts this Room object to a plain dict so Flask can return it as JSON
        return {
            "id": self.id,
            "room_number": self.room_number,
            "floor": self.floor,
            "type": self.type,
            "status": self.status,
            "price_per_night": self.price_per_night
        }

class Reservation(db.Model):
    __tablename__ = 'reservations'

    id = db.Column(db.Integer, primary_key=True)
    guest_name = db.Column(db.String(100), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey('rooms.id'), nullable=False)
    check_in = db.Column(db.String(20), nullable=False)
    check_out = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(20), default='CONFIRMED')  # CONFIRMED, CHECKED_IN, CHECKED_OUT
    created_at = db.Column(db.String(30), default=lambda: datetime.utcnow().isoformat())

    room = db.relationship('Room', lazy='joined')

    def to_dict(self):
        return {
            "id": self.id,
            "guest_name": self.guest_name,
            "room_id": self.room_id,
            "room_number": self.room.room_number if self.room else None,
            "check_in": self.check_in,
            "check_out": self.check_out,
            "status": self.status,
            "created_at": self.created_at
        }

# ----- Create all tables when the app starts -----
with app.app_context():
    db.create_all()
    logger.info("Database tables created successfully")

# ----- Kafka Setup -----
try:
    producer = KafkaProducer(
        bootstrap_servers=[os.environ.get('KAFKA_BROKER', 'localhost:9092')],
        value_serializer=lambda v: json.dumps(v).encode('utf-8')
    )
    logger.info("Connected to Kafka successfully")
except Exception as e:
    logger.error(f"Could not connect to Kafka: {e}")
    producer = None

def start_kafka_consumer():
    try:
        consumer = KafkaConsumer(
            'room-status-events',
            bootstrap_servers=[os.environ.get('KAFKA_BROKER', 'localhost:9092')],
            value_deserializer=lambda m: json.loads(m.decode('utf-8')),
            group_id='reservation-service',
            auto_offset_reset='latest',
        )
        logger.info("Reservation Kafka consumer started")
        for message in consumer:
            event = message.value
            source = event.get('source', '')
            status = event.get('status', '')
            room_number = str(event.get('room_id', ''))

            if source == 'housekeeping' and status == 'AVAILABLE':
                with app.app_context():
                    room = Room.query.filter_by(room_number=room_number).first()
                    if room:
                        room.status = 'AVAILABLE'
                        db.session.commit()
                        logger.info(f"Room {room_number} marked AVAILABLE in DB")
    except Exception as e:
        logger.error(f"Reservation Kafka consumer error: {e}")

consumer_thread = threading.Thread(target=start_kafka_consumer, daemon=True)
consumer_thread.start()

# Update publish_room_event to include floor and type
def publish_room_event(room_id, room_number, status, guest_name="", floor=None, room_type=None):
    """
    Helper function — sends a Kafka message whenever a room status changes.
    Any service listening to 'room-status-events' will receive this.
    """
    if producer:
        event = {
            "room_id": room_number,
            "room_number": room_number,
            "status": status,
            "guest_name": guest_name,
            "timestamp": datetime.utcnow().isoformat(),
            "source": "reservation-service",
            "floor": floor,
            "type": room_type,
        }
        producer.send('room-status-events', value=event)
        producer.flush()
        logger.info(f"Kafka event sent — Room {room_number}: {status}")


# ============================================================
# ENDPOINT 1: Add a new room to the hotel
# URL: POST http://localhost:5001/rooms
# Example body: {"room_number": "101", "floor": 1, "type": "SINGLE", "price_per_night": 120}
# ============================================================
@app.route('/rooms', methods=['POST'])
def add_room():
    data = request.get_json()

    if not data or 'room_number' not in data or 'floor' not in data or 'type' not in data:
        return jsonify({"error": "room_number, floor, and type are required"}), 400

    # Check if room already exists
    existing = Room.query.filter_by(room_number=data['room_number']).first()
    if existing:
        return jsonify({"error": f"Room {data['room_number']} already exists"}), 409

    room = Room(
        room_number=data['room_number'],
        floor=data['floor'],
        type=data['type'],
        price_per_night=data.get('price_per_night', 100.0)
    )
    db.session.add(room)
    db.session.commit()

    logger.info(f"New room added: {room.room_number}")
    return jsonify({"message": "Room added", "room": room.to_dict()}), 201


# ============================================================
# ENDPOINT 2: Get all rooms (with optional status filter)
# URL: GET http://localhost:5001/rooms
# URL: GET http://localhost:5001/rooms?status=AVAILABLE
# ============================================================
@app.route('/rooms', methods=['GET'])
def get_rooms():
    status_filter = request.args.get('status')  # Optional ?status=AVAILABLE

    if status_filter:
        rooms = Room.query.filter_by(status=status_filter).all()
    else:
        rooms = Room.query.all()

    return jsonify({"rooms": [r.to_dict() for r in rooms], "count": len(rooms)}), 200


# ============================================================
# ENDPOINT 3: Create a new reservation (book a room)
# URL: POST http://localhost:5001/reservations
# Example body: {"guest_name": "Alice", "room_id": 1, "check_in": "2025-05-01", "check_out": "2025-05-03"}
# ============================================================
@app.route('/reservations', methods=['POST'])
def create_reservation():
    data = request.get_json()

    if not data or 'guest_name' not in data or 'room_id' not in data:
        return jsonify({"error": "guest_name and room_id are required"}), 400

    # Check the room exists and is available
    room = Room.query.get(data['room_id'])
    if not room:
        return jsonify({"error": "Room not found"}), 404
    if room.status != 'AVAILABLE':
        return jsonify({"error": f"Room is not available — current status: {room.status}"}), 400

    # Create the reservation
    reservation = Reservation(
        guest_name=data['guest_name'],
        room_id=data['room_id'],
        check_in=data.get('check_in', ''),
        check_out=data.get('check_out', '')
    )
    db.session.add(reservation)

    # Mark the room as RESERVED
    room.status = 'RESERVED'
    db.session.commit()

    # Tell Kafka about the status change
    publish_room_event(room.id, room.room_number, 'RESERVED', data['guest_name'], floor=room.floor, room_type=room.type)

    logger.info(f"Reservation created for {data['guest_name']} in room {room.room_number}")
    return jsonify({"message": "Reservation created", "reservation": reservation.to_dict()}), 201


# ============================================================
# ENDPOINT 4: Check a guest IN
# URL: PUT http://localhost:5001/reservations/<id>/checkin
# ============================================================
@app.route('/reservations/<int:reservation_id>/checkin', methods=['PUT'])
def check_in(reservation_id):
    reservation = Reservation.query.get(reservation_id)
    if not reservation:
        return jsonify({"error": "Reservation not found"}), 404

    room = Room.query.get(reservation.room_id)

    # Update statuses
    reservation.status = 'CHECKED_IN'
    room.status = 'OCCUPIED'
    db.session.commit()

    # Tell Kafka — room is now OCCUPIED
    publish_room_event(room.id, room.room_number, 'OCCUPIED', reservation.guest_name, floor=room.floor, room_type=room.type)

    logger.info(f"Guest {reservation.guest_name} checked into room {room.room_number}")
    return jsonify({"message": f"{reservation.guest_name} checked in to room {room.room_number}"}), 200


# ============================================================
# ENDPOINT 5: Check a guest OUT
# URL: PUT http://localhost:5001/reservations/<id>/checkout
# This is the most important one — it triggers the Kafka chain!
# Room becomes DIRTY → housekeeping gets notified
# ============================================================
@app.route('/reservations/<int:reservation_id>/checkout', methods=['PUT'])
def check_out(reservation_id):
    reservation = Reservation.query.get(reservation_id)
    if not reservation:
        return jsonify({"error": "Reservation not found"}), 404

    room = Room.query.get(reservation.room_id)

    # Update statuses
    reservation.status = 'CHECKED_OUT'
    room.status = 'DIRTY'   # Room needs cleaning after checkout
    db.session.commit()

    # Tell Kafka — room is now DIRTY, housekeeping needs to clean it
    publish_room_event(room.id, room.room_number, 'DIRTY', reservation.guest_name, floor=room.floor, room_type=room.type)

    logger.info(f"Guest {reservation.guest_name} checked out of room {room.room_number} — room is now DIRTY")
    return jsonify({"message": f"{reservation.guest_name} checked out. Room {room.room_number} marked DIRTY."}), 200


# ============================================================
# ENDPOINT 6: Get all reservations
# URL: GET http://localhost:5001/reservations
# ============================================================
@app.route('/reservations', methods=['GET'])
def get_reservations():
    reservations = Reservation.query.all()
    return jsonify({"reservations": [r.to_dict() for r in reservations]}), 200


# ============================================================
# ENDPOINT 7: Health check
# URL: GET http://localhost:5001/health
# ============================================================
@app.route('/health', methods=['GET'])
def health_check():
    return jsonify({"status": "reservation service is running"}), 200


# ----- Start the server -----
if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5001, debug=True)
