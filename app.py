from flask import Flask, request, jsonify, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from flask_bcrypt import Bcrypt
from flask_jwt_extended import JWTManager, create_access_token, jwt_required, get_jwt_identity
from flask_cors import CORS
from flask_mail import Mail, Message
from datetime import datetime, timedelta
import logging
import os
import secrets
import warnings
from dotenv import load_dotenv

load_dotenv()
warnings.filterwarnings('ignore', category=UserWarning)

try:
    import ollama
except ImportError:
    ollama = None

from model_loader import (
    BONE_CLASSES,
    EYE_CATEGORIES,
    BRAIN_CLASSES,
    CheckpointUnavailableError,
    ImageValidationError,
    registry,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("health_diagnosis.api")

# Initialize Flask app
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IS_CLOUD_RUN = bool(os.environ.get('K_SERVICE'))
app = Flask(__name__)

# Configuration (sourced from environment variables; ephemeral runtime fallback for local dev)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY') or secrets.token_hex(32)
_default_db_uri = 'sqlite:////tmp/health_diagnosis.db' if IS_CLOUD_RUN else 'sqlite:///health_diagnosis.db'
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URI') or _default_db_uri
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['JWT_SECRET_KEY'] = os.environ.get('JWT_SECRET_KEY') or secrets.token_hex(32)
app.config['JWT_ACCESS_TOKEN_EXPIRES'] = timedelta(days=7)
_default_upload_dir = '/tmp/uploads' if IS_CLOUD_RUN else os.path.join(BASE_DIR, 'uploads')
app.config['UPLOAD_FOLDER'] = os.environ.get('UPLOAD_FOLDER', _default_upload_dir)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size

# Email configuration (configured via environment variables)
app.config['MAIL_SERVER'] = os.environ.get('MAIL_SERVER', 'smtp.gmail.com')
app.config['MAIL_PORT'] = int(os.environ.get('MAIL_PORT', 587))
app.config['MAIL_USE_TLS'] = os.environ.get('MAIL_USE_TLS', 'true').lower() == 'true'
app.config['MAIL_USERNAME'] = os.environ.get('MAIL_USERNAME', '')
app.config['MAIL_PASSWORD'] = os.environ.get('MAIL_PASSWORD', '')

DEFAULT_CORS_ORIGINS = [
    'https://health-diagnosis-one.vercel.app',
    'http://localhost:3000',
    'http://127.0.0.1:3000',
]
_env_cors = os.environ.get('CORS_ORIGINS', '').strip()
ALLOWED_CORS_ORIGINS = (
    [origin.strip().rstrip('/') for origin in _env_cors.split(',') if origin.strip()]
    if _env_cors
    else DEFAULT_CORS_ORIGINS
)

# Initialize extensions
db = SQLAlchemy(app)
bcrypt = Bcrypt(app)
jwt = JWTManager(app)
CORS(
    app,
    resources={r"/*": {"origins": ALLOWED_CORS_ORIGINS}},
    supports_credentials=True,
    allow_headers=["Content-Type", "Authorization"],
    methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
)
mail = Mail(app)

# Create upload folder
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

_skip_preload = os.environ.get('SKIP_MODEL_PRELOAD', '').lower() in ('1', 'true', 'yes')
logger.info(
    "Starting Health Diagnosis API (cloud_run=%s, port=%s, skip_preload=%s, cors_origins=%s)",
    IS_CLOUD_RUN,
    os.environ.get('PORT', '5000'),
    _skip_preload,
    ALLOWED_CORS_ORIGINS,
)
logger.info("Checkpoint availability on disk: %s", registry.health_summary())

# Optional startup model validation / warmup (set SKIP_MODEL_PRELOAD=1 for instant Cloud Run boot)
if not _skip_preload:
    for loader_name, loader_fn in [
        ('brain', registry.get_brain_model),
        ('eye', registry.get_eye_model),
        ('bone_yolo', registry.get_bone_yolo),
        ('bone_resnet', registry.get_bone_resnet),
    ]:
        try:
            loader_fn()
        except Exception as exc:
            logger.warning("Startup model preload skipped for %s: %s", loader_name, exc)

# Database Models
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    full_name = db.Column(db.String(120))
    phone = db.Column(db.String(20))
    date_of_birth = db.Column(db.Date)
    gender = db.Column(db.String(10))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_doctor = db.Column(db.Boolean, default=False)
    specialization = db.Column(db.String(100))
    license_number = db.Column(db.String(50))
    
    predictions = db.relationship('Prediction', backref='user', lazy=True, cascade='all, delete-orphan')
    consultations_as_patient = db.relationship('Consultation', foreign_keys='Consultation.patient_id', 
                                               backref='patient', lazy=True, cascade='all, delete-orphan')
    consultations_as_doctor = db.relationship('Consultation', foreign_keys='Consultation.doctor_id', 
                                              backref='doctor', lazy=True)

class Prediction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    image_path = db.Column(db.String(200), nullable=False)
    predicted_class = db.Column(db.String(100), nullable=False)
    confidence = db.Column(db.Float, nullable=False)
    all_predictions = db.Column(db.Text)  # JSON string of all class probabilities
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    notes = db.Column(db.Text)
    
    consultation = db.relationship('Consultation', backref='prediction', uselist=False, cascade='all, delete-orphan')

class Consultation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    prediction_id = db.Column(db.Integer, db.ForeignKey('prediction.id'))
    status = db.Column(db.String(20), default='pending')  # pending, accepted, completed, cancelled
    symptoms = db.Column(db.Text)
    doctor_notes = db.Column(db.Text)
    prescription = db.Column(db.Text)
    appointment_date = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

# Create database tables
with app.app_context():
    db.create_all()

# Routes

@app.route('/')
def index():
    return jsonify({
        'message': 'Health Diagnosis AI Multi-Modal Platform API',
        'version': '2.0',
        'status': 'operational',
        'endpoints': {
            'auth': ['/api/register', '/api/login', '/api/profile'],
            'brain_cancer': ['/api/brain/health', '/api/brain/predict'],
            'eye_disease': ['/api/eye/health', '/api/eye/predict'],
            'bone_fracture': ['/api/bone/health', '/api/bone/predict'],
            'consultation': ['/api/consultations', '/api/consultations/<id>', '/api/doctors']
        }
    })

# Authentication Routes

@app.route('/api/register', methods=['POST'])
def register():
    try:
        data = request.get_json()
        
        # Validate required fields
        if not data.get('username') or not data.get('email') or not data.get('password'):
            return jsonify({'error': 'Username, email, and password are required'}), 400
        
        # Check if user exists
        if User.query.filter_by(username=data['username']).first():
            return jsonify({'error': 'Username already exists'}), 400
        
        if User.query.filter_by(email=data['email']).first():
            return jsonify({'error': 'Email already exists'}), 400
        
        # Hash password
        hashed_password = bcrypt.generate_password_hash(data['password']).decode('utf-8')
        
        # Create user
        user = User(
            username=data['username'],
            email=data['email'],
            password=hashed_password,
            full_name=data.get('full_name'),
            phone=data.get('phone'),
            gender=data.get('gender'),
            is_doctor=data.get('is_doctor', False),
            specialization=data.get('specialization'),
            license_number=data.get('license_number')
        )
        
        if data.get('date_of_birth'):
            user.date_of_birth = datetime.strptime(data['date_of_birth'], '%Y-%m-%d').date()
        
        db.session.add(user)
        db.session.commit()
        
        # Create access token
        access_token = create_access_token(identity=str(user.id))
        
        return jsonify({
            'message': 'User registered successfully',
            'access_token': access_token,
            'user': {
                'id': user.id,
                'username': user.username,
                'email': user.email,
                'full_name': user.full_name,
                'is_doctor': user.is_doctor
            }
        }), 201
    
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/login', methods=['POST'])
def login():
    try:
        data = request.get_json()
        
        if not data.get('username') or not data.get('password'):
            return jsonify({'error': 'Username and password are required'}), 400
        
        # Find user
        user = User.query.filter_by(username=data['username']).first()
        
        if not user or not bcrypt.check_password_hash(user.password, data['password']):
            return jsonify({'error': 'Invalid username or password'}), 401
        
        # Create access token
        access_token = create_access_token(identity=str(user.id))
        
        return jsonify({
            'message': 'Login successful',
            'access_token': access_token,
            'user': {
                'id': user.id,
                'username': user.username,
                'email': user.email,
                'full_name': user.full_name,
                'is_doctor': user.is_doctor,
                'specialization': user.specialization
            }
        }), 200
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID', '')
GOOGLE_CLIENT_SECRET = os.environ.get('GOOGLE_CLIENT_SECRET', '')

@app.route('/api/auth/google', methods=['POST'])
def google_auth():
    try:
        data = request.get_json(silent=True) or {}
        credential = data.get('credential')
        email = data.get('email', '').strip().lower()
        name = data.get('name', '').strip()
        google_id = str(data.get('sub') or data.get('google_id') or 'google_user')
        picture = data.get('picture', '')

        # If a Google ID token credential was provided, verify with Google tokeninfo
        if credential:
            try:
                import urllib.request
                import json
                req = urllib.request.Request(
                    f"https://oauth2.googleapis.com/tokeninfo?id_token={credential}",
                    headers={'User-Agent': 'Health-Diagnosis-Backend'}
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    token_info = json.loads(resp.read().decode('utf-8'))
                    if token_info.get('email'):
                        email = token_info.get('email').strip().lower()
                        name = token_info.get('name') or name
                        picture = token_info.get('picture') or picture
                        google_id = str(token_info.get('sub') or google_id)
            except Exception as ex:
                logger.warning(f"Google token online verification note: {ex}")
        
        if not email:
            return jsonify({'error': 'Google authentication requires email'}), 400
        
        # Check if user with this email already exists
        user = User.query.filter_by(email=email).first()
        
        if not user:
            # Generate clean username from email or name
            base_username = email.split('@')[0]
            clean_base = ''.join(c for c in base_username if c.isalnum() or c == '_').lower() or 'google_user'
            username = clean_base
            counter = 1
            while User.query.filter_by(username=username).first():
                username = f"{clean_base}_{counter}"
                counter += 1
            
            # Create user
            random_pw = bcrypt.generate_password_hash(f"google_{google_id}_{datetime.utcnow()}").decode('utf-8')
            user = User(
                username=username,
                email=email,
                password=random_pw,
                full_name=name or username,
                is_doctor=False
            )
            db.session.add(user)
            db.session.commit()
            
        access_token = create_access_token(identity=str(user.id))
        
        return jsonify({
            'message': 'Google authentication successful',
            'access_token': access_token,
            'user': {
                'id': user.id,
                'username': user.username,
                'email': user.email,
                'full_name': user.full_name,
                'is_doctor': user.is_doctor,
                'specialization': user.specialization,
                'picture': picture
            }
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': f'Google auth error: {str(e)}'}), 500

@app.route('/api/profile', methods=['GET', 'PUT'])
@jwt_required()
def profile():
    try:
        user_id = int(get_jwt_identity())
        user = User.query.get(user_id)
        
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        if request.method == 'GET':
            return jsonify({
                'id': user.id,
                'username': user.username,
                'email': user.email,
                'full_name': user.full_name,
                'phone': user.phone,
                'date_of_birth': user.date_of_birth.isoformat() if user.date_of_birth else None,
                'gender': user.gender,
                'is_doctor': user.is_doctor,
                'specialization': user.specialization,
                'license_number': user.license_number,
                'created_at': user.created_at.isoformat()
            }), 200
        
        elif request.method == 'PUT':
            data = request.get_json()
            
            # Update fields
            if data.get('full_name'):
                user.full_name = data['full_name']
            if data.get('phone'):
                user.phone = data['phone']
            if data.get('gender'):
                user.gender = data['gender']
            if data.get('date_of_birth'):
                user.date_of_birth = datetime.strptime(data['date_of_birth'], '%Y-%m-%d').date()
            
            db.session.commit()
            
            return jsonify({'message': 'Profile updated successfully'}), 200
    
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/predictions', methods=['GET'])
@jwt_required(optional=True)
def get_predictions():
    return jsonify([]), 200

@app.route('/api/images/<filename>')
def get_image(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

# Consultation Routes

@app.route('/api/consultations', methods=['GET', 'POST'])
@jwt_required()
def consultations():
    try:
        user_id = int(get_jwt_identity())
        user = User.query.get(user_id)
        
        if request.method == 'GET':
            if user.is_doctor:
                # Get consultations for doctor
                consults = Consultation.query.filter_by(doctor_id=user_id).order_by(Consultation.created_at.desc()).all()
            else:
                # Get consultations for patient
                consults = Consultation.query.filter_by(patient_id=user_id).order_by(Consultation.created_at.desc()).all()
            
            result = []
            for consult in consults:
                result.append({
                    'id': consult.id,
                    'patient_name': consult.patient.full_name or consult.patient.username,
                    'doctor_name': consult.doctor.full_name if consult.doctor else 'Not assigned',
                    'status': consult.status,
                    'symptoms': consult.symptoms,
                    'appointment_date': consult.appointment_date.isoformat() if consult.appointment_date else None,
                    'created_at': consult.created_at.isoformat()
                })
            
            return jsonify(result), 200
        
        elif request.method == 'POST':
            data = request.get_json()
            
            consultation = Consultation(
                patient_id=user_id,
                prediction_id=data.get('prediction_id'),
                symptoms=data.get('symptoms'),
                doctor_id=data.get('doctor_id')
            )
            
            db.session.add(consultation)
            db.session.commit()
            
            return jsonify({
                'message': 'Consultation request created successfully',
                'consultation_id': consultation.id
            }), 201
    
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/consultations/<int:consultation_id>', methods=['GET', 'PUT'])
@jwt_required()
def consultation_detail(consultation_id):
    try:
        user_id = int(get_jwt_identity())
        consultation = Consultation.query.get(consultation_id)
        
        if not consultation:
            return jsonify({'error': 'Consultation not found'}), 404
        
        # Check authorization
        if consultation.patient_id != user_id and consultation.doctor_id != user_id:
            return jsonify({'error': 'Unauthorized'}), 403
        
        if request.method == 'GET':
            result = {
                'id': consultation.id,
                'patient': {
                    'id': consultation.patient.id,
                    'name': consultation.patient.full_name or consultation.patient.username,
                    'email': consultation.patient.email
                },
                'doctor': {
                    'id': consultation.doctor.id,
                    'name': consultation.doctor.full_name,
                    'specialization': consultation.doctor.specialization
                } if consultation.doctor else None,
                'status': consultation.status,
                'symptoms': consultation.symptoms,
                'doctor_notes': consultation.doctor_notes,
                'prescription': consultation.prescription,
                'appointment_date': consultation.appointment_date.isoformat() if consultation.appointment_date else None,
                'created_at': consultation.created_at.isoformat(),
                'updated_at': consultation.updated_at.isoformat()
            }
            
            if consultation.prediction:
                result['prediction'] = {
                    'id': consultation.prediction.id,
                    'predicted_class': consultation.prediction.predicted_class,
                    'confidence': consultation.prediction.confidence
                }
            
            return jsonify(result), 200
        
        elif request.method == 'PUT':
            data = request.get_json()
            user = User.query.get(user_id)
            
            # Update consultation
            if user.is_doctor and consultation.doctor_id == user_id:
                if data.get('status'):
                    consultation.status = data['status']
                if data.get('doctor_notes'):
                    consultation.doctor_notes = data['doctor_notes']
                if data.get('prescription'):
                    consultation.prescription = data['prescription']
                if data.get('appointment_date'):
                    consultation.appointment_date = datetime.fromisoformat(data['appointment_date'])
            else:
                if data.get('symptoms'):
                    consultation.symptoms = data['symptoms']
            
            db.session.commit()
            
            return jsonify({'message': 'Consultation updated successfully'}), 200
    
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/doctors', methods=['GET'])
@jwt_required()
def get_doctors():
    try:
        doctors = User.query.filter_by(is_doctor=True).all()
        
        result = []
        for doctor in doctors:
            result.append({
                'id': doctor.id,
                'name': doctor.full_name or doctor.username,
                'specialization': doctor.specialization,
                'email': doctor.email
            })
        
        return jsonify(result), 200
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# Medical Chatbot Route
@app.route('/api/chat', methods=['POST'])
@jwt_required(optional=True)
def chat():
    try:
        data = request.get_json()
        user_message = data.get('message', '').strip()
        
        if not user_message:
            return jsonify({'error': 'Message is required'}), 400
        
        # Medical-only system prompt
        system_prompt = """You are a professional medical assistant for Health Diagnosis AI platform. 

STRICT RULES:
1. ONLY answer questions related to:
   - Brain health, neurology, MRI diagnostics, and tumors (Glioma, Meningioma, Pituitary)
   - Eye health, ophthalmology, retinal imaging, and conditions (Cataracts, Glaucoma, Diabetic Retinopathy)
   - Orthopedics, bone fractures, radiography, trauma, and skeletal health
   - General health symptoms, medical scanning workflows, and diagnostics
   
2. If the question is NOT about health or medical topics, respond EXACTLY with:
   "I'm a medical assistant specialized in clinical diagnosis. I can only answer questions about health conditions, medical symptoms, and diagnostic scans. Please ask a health-related question."

3. For SHORT questions like "medicine", "treatment", "cure", "fracture", "mri" - provide relevant, structured clinical information and recommendations.

4. Always include a disclaimer: "This is general medical guidance generated by AI. Please consult a qualified physician or specialist for definitive diagnosis and treatment."

5. Be professional, accurate, and empathetic.
6. Keep responses concise but informative (2-4 paragraphs max).
7. Never provide information on non-medical topics like weather, jokes, recipes, etc.

Now answer the user's question:"""

        # Check if question is medical-related (improved keyword filter)
        medical_keywords = [
            'brain', 'tumor', 'glioma', 'meningioma', 'pituitary', 'mri', 'neurology',
            'eye', 'retina', 'cataract', 'glaucoma', 'diabetic', 'retinopathy', 'vision',
            'bone', 'fracture', 'x-ray', 'radiology', 'orthopedic', 'elbow', 'wrist',
            'shoulder', 'arm', 'finger', 'humerus', 'cast', 'splint', 'trauma',
            'treatment', 'symptom', 'disease', 'condition', 'pain', 'swelling',
            'prescription', 'medication', 'doctor', 'physician', 'diagnosis',
            'medicine', 'drug', 'therapy', 'cure', 'heal', 'remedy', 'health', 'scan'
        ]
        
        # Also allow short follow-up medical terms
        short_medical_terms = ['medicine', 'treatment', 'cure', 'drug', 'scan', 'remedy', 'fracture', 'mri', 'xray']
        
        is_medical = any(keyword in user_message.lower() for keyword in medical_keywords)
        is_short_medical = any(term == user_message.lower().strip() for term in short_medical_terms)
        
        if not is_medical and not is_short_medical:
            # Check if it's clearly non-medical
            non_medical_keywords = [
                'weather', 'joke', 'recipe', 'movie', 'music', 'sport', 'game',
                'politics', 'news', 'stock', 'math', 'calculate', 'translate'
            ]
            if any(keyword in user_message.lower() for keyword in non_medical_keywords):
                return jsonify({
                    'response': "I'm a medical assistant specialized in clinical diagnosis. I can only answer questions about health conditions, medical symptoms, and diagnostic scans. Please ask a health-related question.",
                    'is_medical': False
                }), 200
        
        if ollama is None:
            return jsonify({'error': 'Ollama client is not installed on this server.'}), 503

        # Call Ollama API
        response = ollama.chat(
            model='llama3.2',
            messages=[
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_message}
            ]
        )
        
        bot_response = response['message']['content']
        
        # Add disclaimer if not already present
        if 'consult' not in bot_response.lower() and 'disclaimer' not in bot_response.lower():
            bot_response += "\n\n⚕️ Disclaimer: This is general medical information. Please consult a qualified physician for proper diagnosis and treatment."
        
        return jsonify({
            'response': bot_response,
            'is_medical': True
        }), 200
    
    except Exception as e:
        return jsonify({'error': f'Chat error: {str(e)}'}), 500

# Unified Health Endpoint (with /health and /healthz aliases for Cloud Run probes)
@app.route('/api/health', methods=['GET'])
@app.route('/health', methods=['GET'])
@app.route('/healthz', methods=['GET'])
def overall_health():
    summary = registry.health_summary()
    all_required_present = (
        summary['brain']['weights_present']
        and summary['eye']['weights_present']
        and summary['bone']['yolov8_present']
        and summary['bone']['resnet_present']
    )
    return jsonify({
        'status': 'ok' if all_required_present else 'degraded',
        'models': summary,
        'disclaimer': 'Educational AI decision-support platform, not a medical diagnosis.',
    }), (200 if all_required_present else 503)


# Brain Cancer Endpoints
@app.route('/api/brain/health', methods=['GET'])
def brain_health():
    try:
        _, device, _ = registry.get_brain_model()
        loaded = True
        dev_str = str(device)
        err_msg = None
    except Exception as exc:
        loaded = False
        dev_str = 'unavailable'
        err_msg = str(exc)
    return jsonify({
        'status': 'ok' if loaded else 'degraded',
        'model_loaded': loaded,
        'device': dev_str,
        'classes': BRAIN_CLASSES,
        'error': err_msg,
    }), (200 if loaded else 503)


@app.route('/api/brain/predict', methods=['POST'])
def brain_predict():
    file = request.files.get('file') or request.files.get('image')
    if not file:
        return jsonify({'success': False, 'detail': 'No image file provided'}), 400

    try:
        file_bytes = file.read()
        result = registry.predict_brain(file_bytes)
        return jsonify(result), 200
    except ImageValidationError as exc:
        return jsonify({'success': False, 'detail': str(exc)}), 400
    except CheckpointUnavailableError as exc:
        return jsonify({'success': False, 'detail': str(exc)}), 503
    except Exception as exc:
        logger.exception("Brain MRI inference error")
        return jsonify({'success': False, 'detail': f'Inference error: {str(exc)}'}), 500


# Eye Disease Endpoints
@app.route('/api/eye/health', methods=['GET'])
def eye_health():
    try:
        registry.get_eye_model()
        loaded = True
        err_msg = None
    except Exception as exc:
        loaded = False
        err_msg = str(exc)
    return jsonify({
        'status': 'ok' if loaded else 'degraded',
        'model_loaded': loaded,
        'architecture': 'VGG16 (Fine-tuned CNN)',
        'categories': EYE_CATEGORIES,
        'error': err_msg,
    }), (200 if loaded else 503)


@app.route('/api/eye/predict', methods=['POST'])
def eye_predict():
    file = request.files.get('file') or request.files.get('image')
    if not file:
        return jsonify({'success': False, 'detail': 'No image file provided'}), 400

    try:
        file_bytes = file.read()
        result = registry.predict_eye(file_bytes)
        return jsonify(result), 200
    except ImageValidationError as exc:
        return jsonify({'success': False, 'detail': str(exc)}), 400
    except CheckpointUnavailableError as exc:
        return jsonify({'success': False, 'detail': str(exc)}), 503
    except Exception as exc:
        logger.exception("Eye disease inference error")
        return jsonify({'success': False, 'detail': f'Inference error: {str(exc)}'}), 500


# Bone Fracture Endpoints (Genuine YOLOv8m & Faster R-CNN ResNet-50 Inference)
@app.route('/api/bone/health', methods=['GET'])
def bone_health():
    summary = registry.health_summary()['bone']
    available_models = []
    if summary['yolov8_present']:
        available_models.append('YoloV8')
    if summary['resnet_present']:
        available_models.append('FastRCNN with ResNet')
    if summary['vgg16_present']:
        available_models.append('VGG16')
    return jsonify({
        'status': 'ok' if available_models else 'degraded',
        'models': ['YoloV8', 'FastRCNN with ResNet', 'VGG16'],
        'available_models': available_models,
        'checkpoints': summary,
        'classes': BONE_CLASSES,
        'dataset': 'Kaggle Bone Fracture Detection Computer Vision Project',
    }), (200 if available_models else 503)


@app.route('/api/bone/predict', methods=['POST'])
def bone_predict():
    file = request.files.get('file') or request.files.get('image')
    if not file:
        return jsonify({'success': False, 'detail': 'No radiograph image provided'}), 400

    try:
        model_name = request.form.get('model_name', 'YoloV8')
        try:
            threshold = float(request.form.get('confidence_threshold', 0.25))
        except ValueError:
            return jsonify({'success': False, 'detail': 'Invalid confidence_threshold numeric value'}), 400

        file_bytes = file.read()
        result = registry.predict_bone(
            file_bytes=file_bytes,
            model_name=model_name,
            confidence_threshold=threshold,
        )
        return jsonify(result), 200
    except ImageValidationError as exc:
        return jsonify({'success': False, 'detail': str(exc)}), 400
    except CheckpointUnavailableError as exc:
        return jsonify({'success': False, 'detail': str(exc)}), 503
    except Exception as exc:
        logger.exception("Bone fracture inference error")
        return jsonify({'success': False, 'detail': f'Bone fracture inference error: {str(exc)}'}), 500

# Static file serving for brain assets and samples
@app.route('/assets/<path:filename>')
def serve_assets(filename):
    return send_from_directory(os.path.join(BASE_DIR, 'frontend', 'public', 'assets'), filename)

@app.route('/samples/<path:filename>')
def serve_samples(filename):
    return send_from_directory(os.path.join(BASE_DIR, 'frontend', 'public', 'samples'), filename)

# Error handlers

@app.errorhandler(404)
def not_found(error):
    return jsonify({'error': 'Not found'}), 404

@app.errorhandler(500)
def internal_error(error):
    return jsonify({'error': 'Internal server error'}), 500

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(debug=False, host='0.0.0.0', port=port)
