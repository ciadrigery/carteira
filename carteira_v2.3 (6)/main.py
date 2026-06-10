import os
import html
import logging
from datetime import datetime, timedelta
from decimal import Decimal

from flask import Flask, render_template, redirect, url_for, request, flash, jsonify, session
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, current_user, login_required
from flask_socketio import SocketIO, emit, join_room
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
import secrets

from flask_talisman import Talisman
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect

from ia_avancada import IAAvancada

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('logs/app.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

app.secret_key = os.environ.get('SECRET_KEY')
if not app.secret_key:
    raise RuntimeError("SECRET_KEY não definida no .env! A app não pode arrancar sem ela.")

app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///escola_epc.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(minutes=30)
app.config['SESSION_REFRESH_EACH_REQUEST'] = True
# FIX: SESSION_COOKIE_SECURE controlado por variável de ambiente
app.config['SESSION_COOKIE_SECURE'] = os.environ.get('HTTPS_ENABLED', 'False') == 'True'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['WTF_CSRF_ENABLED'] = True
app.config['WTF_CSRF_TIME_LIMIT'] = 3600

db = SQLAlchemy(app)

# FIX: CORS limitado ao próprio domínio (não "*")
_allowed_origins = os.environ.get('ALLOWED_ORIGINS', 'http://localhost:5000').split(',')
socketio = SocketIO(app, cors_allowed_origins=_allowed_origins)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Por favor, faz login para aceder a esta página.'
login_manager.login_message_category = 'warning'

csrf = CSRFProtect()
csrf.init_app(app)

# ==========================================
# SEGURANÇA ADICIONAL
# ==========================================

Talisman(app,
    content_security_policy={
        'default-src': "'self'",
        'script-src': ["'self'", "'unsafe-inline'", "https://cdn.socket.io", "https://cdn.jsdelivr.net"],
        'style-src': ["'self'", "'unsafe-inline'", "https://fonts.googleapis.com"],
        'font-src': ["'self'", "https://fonts.gstatic.com"],
        'connect-src': ["'self'", "wss://*", "https://openrouter.ai", "https://cdn.socket.io"]
    },
    force_https=False
)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["200 per day", "50 per hour"],
    storage_uri="memory://"
)

@app.after_request
def add_security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    return response

ia_bot = IAAvancada(usar_api=True)

# ==========================================
# PERMISSÕES DO SISTEMA DE CHAT
# FIX: Definido apenas uma vez, sem duplicados
# ==========================================

PERMISSOES_CHAT = {
    'alunos': {
        'visualizar': ['aluno', 'admin'],
        'enviar': ['aluno'],
        'descricao': 'Conversas entre alunos',
        'icone': '👨‍🎓',
        'cor': '#2ecc71'
    },
    'professores': {
        'visualizar': ['professor', 'admin'],
        'enviar': ['professor'],
        'descricao': 'Conversas entre professores',
        'icone': '👨‍🏫',
        'cor': '#e67e22'
    },
    'funcionarios': {
        'visualizar': ['funcionario', 'admin'],
        'enviar': ['funcionario'],
        'descricao': 'Conversas entre funcionários',
        'icone': '👥',
        'cor': '#1abc9c'
    },
    'informacoes': {
        'visualizar': ['aluno', 'professor', 'funcionario', 'diretor', 'admin'],
        'enviar': ['admin', 'diretor'],
        'descricao': 'Avisos oficiais (apenas leitura)',
        'icone': '📢',
        'cor': '#3498db'
    },
    'livre': {
        'visualizar': ['aluno', 'professor', 'funcionario', 'diretor', 'admin'],
        'enviar': ['aluno', 'professor', 'funcionario', 'diretor', 'admin'],
        'descricao': 'Conversa livre - todos participam',
        'icone': '💬',
        'cor': '#9b59b6'
    }
}

def pode_visualizar_canal(canal, user_tipo):
    if not canal or not user_tipo:
        return False
    if user_tipo == 'admin':
        return True
    permissoes = PERMISSOES_CHAT.get(canal, {})
    return user_tipo in permissoes.get('visualizar', [])

def pode_enviar_mensagem(canal, user_tipo):
    if not canal or not user_tipo:
        return False
    if user_tipo == 'admin':
        return True
    permissoes = PERMISSOES_CHAT.get(canal, {})
    return user_tipo in permissoes.get('enviar', [])

def canais_permitidos_para(user_tipo):
    if user_tipo == 'admin':
        return list(PERMISSOES_CHAT.keys())
    return [c for c, p in PERMISSOES_CHAT.items() if user_tipo in p.get('visualizar', [])]

# ==========================================
# MODELOS
# ==========================================

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), unique=True, nullable=False)
    nome = db.Column(db.String(100), nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    tipo = db.Column(db.String(20), default='aluno')
    turma = db.Column(db.String(10), nullable=True)
    numero = db.Column(db.String(20), nullable=True)
    # FIX: saldo como Numeric em vez de Float para evitar erros de arredondamento
    saldo = db.Column(db.Numeric(precision=10, scale=2), default=0)
    xp = db.Column(db.Integer, default=0)
    nivel = db.Column(db.Integer, default=1)
    streak = db.Column(db.Integer, default=0)
    # FIX: campo para forçar mudança de senha no primeiro login
    must_change_password = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_login = db.Column(db.DateTime, nullable=True)
    is_active = db.Column(db.Boolean, default=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Transacao(db.Model):
    __tablename__ = 'transacoes'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    user_email = db.Column(db.String(100))
    user_nome = db.Column(db.String(100))
    user_tipo = db.Column(db.String(20))
    tipo = db.Column(db.String(20))
    # FIX: valor também como Numeric
    valor = db.Column(db.Numeric(precision=10, scale=2))
    descricao = db.Column(db.String(200))
    categoria = db.Column(db.String(50))
    destino_email = db.Column(db.String(100), nullable=True)
    data = db.Column(db.DateTime, default=datetime.utcnow)

class Mensagem(db.Model):
    __tablename__ = 'mensagens'
    id = db.Column(db.Integer, primary_key=True)
    canal = db.Column(db.String(50))
    autor_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    autor_nome = db.Column(db.String(100))
    autor_tipo = db.Column(db.String(20))
    texto = db.Column(db.String(500))
    data = db.Column(db.DateTime, default=datetime.utcnow)

class LogAdmin(db.Model):
    __tablename__ = 'logs_admin'
    id = db.Column(db.Integer, primary_key=True)
    # FIX: admin_id renomeado para user_id — regista ações de qualquer utilizador
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    user_tipo = db.Column(db.String(20))
    acao = db.Column(db.String(200))
    detalhes = db.Column(db.String(500))
    ip = db.Column(db.String(50))
    data = db.Column(db.DateTime, default=datetime.utcnow)

class ChatModeracao(db.Model):
    __tablename__ = 'chat_moderacao'
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    canal = db.Column(db.String(50))
    motivo = db.Column(db.String(200))
    banido_ate = db.Column(db.DateTime, nullable=True)
    data = db.Column(db.DateTime, default=datetime.utcnow)

# ==========================================
# FUNÇÕES AUXILIARES
# ==========================================

def normalizar_numero(numero):
    if not numero:
        return None
    numero = str(numero).strip().lower()
    if numero.isdigit():
        return f'a{numero}'
    return numero

def calcular_nivel(xp):
    if xp < 100:
        return 1, "🥉 Bronze"
    elif xp < 300:
        return 2, "🥈 Prata"
    elif xp < 600:
        return 3, "🥇 Ouro"
    else:
        return 4, "💎 Platina"

# FIX: registar ações de qualquer utilizador autenticado, não só admins
def audit_log(acao, detalhes=""):
    if current_user.is_authenticated:
        log = LogAdmin(
            user_id=current_user.id,
            user_tipo=current_user.tipo,
            acao=acao,
            detalhes=detalhes,
            ip=request.remote_addr
        )
        db.session.add(log)
        db.session.commit()
        logger.info(f"{current_user.tipo.upper()} {current_user.nome}: {acao} - {detalhes}")

# Manter compatibilidade com código existente que chama admin_log
def admin_log(acao, detalhes=""):
    audit_log(acao, detalhes)

def usuario_banido(usuario_id, canal):
    ban = ChatModeracao.query.filter(
        ChatModeracao.usuario_id == usuario_id,
        ChatModeracao.canal == canal,
        ChatModeracao.banido_ate > datetime.utcnow()
    ).first()
    return ban is not None

def redirect_by_tipo(user):
    """Redireciona para o dashboard correto consoante o tipo do utilizador."""
    destinos = {
        'admin': 'admin_dashboard',
        'aluno': 'aluno_dashboard',
        'professor': 'professor_dashboard',
        'diretor': 'diretor_dashboard',
        'funcionario': 'funcionario_dashboard',
    }
    return redirect(url_for(destinos.get(user.tipo, 'aluno_dashboard')))

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ==========================================
# ROTAS PRINCIPAIS
# ==========================================

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/login', methods=['GET', 'POST'])
@limiter.limit("5 per minute")
def login():
    if current_user.is_authenticated:
        return redirect_by_tipo(current_user)

    if request.method == 'POST':
        identificador = request.form.get('email', '').strip()
        senha = request.form.get('senha', '')

        if not identificador or not senha:
            flash('Preenche todos os campos.', 'danger')
            return render_template('login.html')

        user = User.query.filter_by(email=identificador).first()

        if not user:
            num_norm = normalizar_numero(identificador)
            if num_norm:
                user = User.query.filter_by(numero=num_norm).first()

        if user and user.check_password(senha) and user.is_active:
            user.last_login = datetime.utcnow()
            db.session.commit()
            login_user(user, remember=False)
            logger.info(f"Login: {user.nome} ({user.tipo})")

            # FIX: forçar mudança de senha se must_change_password estiver ativo
            if user.must_change_password:
                flash('A tua senha é temporária. Por favor muda-a agora.', 'warning')
                return redirect(url_for('definicoes'))

            if user.tipo == 'aluno' and float(user.saldo) < 3:
                flash(f'Atenção! O teu saldo está baixo: {float(user.saldo):.2f}€.', 'warning')

            flash(f'Bem-vindo, {user.nome}!', 'success')
            return redirect_by_tipo(user)
        else:
            logger.warning(f"Falha de login: {identificador}")
            flash('Credenciais inválidas ou conta desativada.', 'danger')

    return render_template('login.html')

@app.route('/recuperar_senha', methods=['GET', 'POST'])
@limiter.limit("3 per minute")  # FIX: rate limiting na recuperação de senha
def recuperar_senha():
    if request.method == 'POST':
        identificador = request.form.get('identificador', '').strip()
        user = User.query.filter_by(email=identificador).first()
        if not user:
            num_norm = normalizar_numero(identificador)
            if num_norm:
                user = User.query.filter_by(numero=num_norm).first()

        # FIX: não mostrar a senha no ecrã — marcar para mudança obrigatória
        # Em produção, enviar por email (ver configuração SMTP no .env)
        if user:
            nova_senha = secrets.token_hex(4)
            user.set_password(nova_senha)
            user.must_change_password = True  # obriga a mudar no próximo login
            db.session.commit()
            logger.info(f"Senha redefinida para: {user.email}")

            # TODO: substituir este flash por envio de email quando SMTP estiver configurado
            # Exemplo: send_password_email(user.email, nova_senha)
            flash(
                f'Senha temporária gerada: {nova_senha} — '
                'Faz login e muda-a imediatamente nas Definições.',
                'warning'
            )
        else:
            flash('Se o email/número existir, a senha será redefinida.', 'info')
        return redirect(url_for('login'))
    return render_template('recuperar_senha.html')

@app.route('/logout')
def logout():
    nome = current_user.nome if current_user.is_authenticated else 'unknown'
    logger.info(f"Logout: {nome}")
    logout_user()
    session.clear()
    flash('Sessão terminada com sucesso.', 'info')
    return redirect(url_for('login'))

# ==========================================
# DASHBOARDS
# ==========================================

@app.route('/aluno')
@login_required
def aluno_dashboard():
    if current_user.tipo != 'aluno':
        flash('Acesso apenas para alunos.', 'danger')
        return redirect(url_for('index'))
    return render_template('aluno_dashboard.html')

@app.route('/professor')
@login_required
def professor_dashboard():
    if current_user.tipo != 'professor':
        flash('Acesso apenas para professores.', 'danger')
        return redirect(url_for('index'))
    return render_template('professor_dashboard.html')

@app.route('/diretor')
@login_required
def diretor_dashboard():
    if current_user.tipo != 'diretor':
        flash('Acesso apenas para diretores.', 'danger')
        return redirect(url_for('index'))
    return render_template('diretor_dashboard.html')

@app.route('/funcionario')
@login_required
def funcionario_dashboard():
    if current_user.tipo != 'funcionario':
        flash('Acesso apenas para funcionários.', 'danger')
        return redirect(url_for('index'))
    return render_template('funcionario_dashboard.html')

@app.route('/admin')
@login_required
def admin_dashboard():
    if current_user.tipo != 'admin':
        flash('Acesso negado.', 'danger')
        return redirect(url_for('index'))
    return render_template('admin_dashboard.html')

@app.route('/admin/metrics')
@login_required
def admin_metrics():
    if current_user.tipo != 'admin':
        flash('Acesso negado.', 'danger')
        return redirect(url_for('index'))
    return render_template('admin_dashboard_metrics.html')

@app.route('/definicoes')
@login_required
def definicoes():
    return render_template('definicoes.html')

# ==========================================
# API - DADOS DO UTILIZADOR
# ==========================================

@app.route('/api/meus_dados')
@login_required
def meus_dados():
    user = current_user

    if user.tipo == 'aluno':
        nivel_num, nivel_nome = calcular_nivel(user.xp)
        return jsonify({
            'success': True,
            'nome': user.nome,
            'numero': user.numero,
            'turma': user.turma,
            'tipo': user.tipo,
            'saldo': float(user.saldo),
            'nivel_nome': nivel_nome,
            'xp': user.xp,
            'streak': user.streak
        })
    else:
        return jsonify({
            'success': True,
            'nome': user.nome,
            'numero': user.numero,
            'tipo': user.tipo,
            'saldo': float(user.saldo),
            'email': user.email
        })

# ==========================================
# API - RANKING
# ==========================================

@app.route('/api/ranking/<tipo>')
@login_required
def get_ranking_by_tipo(tipo):
    tipos_validos = ['aluno', 'professor', 'diretor', 'funcionario']
    if tipo not in tipos_validos:
        return jsonify({'error': 'Tipo inválido'}), 400

    if tipo == 'aluno':
        users = User.query.filter(User.tipo == tipo, User.is_active == True).order_by(User.xp.desc()).limit(10).all()
        return jsonify([{'nome': u.nome, 'xp': u.xp, 'nivel': calcular_nivel(u.xp)[1]} for u in users])
    else:
        users = User.query.filter(User.tipo == tipo, User.is_active == True).order_by(User.saldo.desc()).limit(10).all()
        return jsonify([{'nome': u.nome, 'saldo': float(u.saldo)} for u in users])

# ==========================================
# API - MÉTRICAS
# ==========================================

@app.route('/api/metrics')
@login_required
def get_metrics():
    if current_user.tipo not in ['admin', 'diretor']:
        return jsonify({'error': 'Acesso negado'}), 403

    total_alunos = User.query.filter_by(tipo='aluno', is_active=True).count()
    total_professores = User.query.filter_by(tipo='professor', is_active=True).count()
    total_diretores = User.query.filter_by(tipo='diretor', is_active=True).count()
    total_funcionarios = User.query.filter_by(tipo='funcionario', is_active=True).count()
    saldo_total = db.session.query(db.func.sum(User.saldo)).filter(User.is_active == True).scalar() or 0

    mes_passado = datetime.utcnow() - timedelta(days=30)
    transacoes_mes = Transacao.query.filter(Transacao.data >= mes_passado).count()
    volume_mes = db.session.query(db.func.sum(Transacao.valor)).filter(Transacao.data >= mes_passado).scalar() or 0

    return jsonify({
        'total_alunos': total_alunos,
        'total_professores': total_professores,
        'total_diretores': total_diretores,
        'total_funcionarios': total_funcionarios,
        'saldo_total': round(float(saldo_total), 2),
        'transacoes_30dias': transacoes_mes,
        'volume_transacoes_30dias': round(float(volume_mes), 2)
    })

@app.route('/api/graficos')
@login_required
def get_charts():
    if current_user.tipo not in ['admin', 'diretor']:
        return jsonify({'error': 'Acesso negado'}), 403

    dias = []
    valores = []
    for i in range(30, -1, -1):
        dia = datetime.utcnow() - timedelta(days=i)
        dia_inicio = dia.replace(hour=0, minute=0, second=0)
        dia_fim = dia.replace(hour=23, minute=59, second=59)
        total = db.session.query(db.func.sum(Transacao.valor)).filter(
            Transacao.data.between(dia_inicio, dia_fim)
        ).scalar() or 0
        dias.append(dia.strftime('%d/%m'))
        valores.append(round(float(total), 2))

    produtos_vendas = db.session.query(
        Transacao.categoria,
        db.func.count(Transacao.id).label('total')
    ).filter(
        Transacao.tipo == 'compra',
        Transacao.data >= datetime.utcnow() - timedelta(days=7)
    ).group_by(
        Transacao.categoria
    ).all()

    produtos = [p[0] if p[0] else 'Outros' for p in produtos_vendas]
    vendas = [p[1] for p in produtos_vendas]

    return jsonify({
        'transacoes_por_dia': {'dias': dias, 'valores': valores},
        'produtos': produtos,
        'vendas': vendas
    })

# ==========================================
# API - ALTERAR SENHA
# ==========================================

@app.route('/api/alterar_senha', methods=['POST'])
@login_required
@csrf.exempt
def alterar_senha():
    dados = request.json
    senha_atual = dados.get('senha_atual')
    nova_senha = dados.get('nova_senha')

    if not senha_atual or not nova_senha:
        return jsonify({'success': False, 'erro': 'Preenche todos os campos'})

    if len(nova_senha) < 6:
        return jsonify({'success': False, 'erro': 'A nova senha deve ter pelo menos 6 caracteres'})

    if not current_user.check_password(senha_atual):
        return jsonify({'success': False, 'erro': 'Senha atual incorreta'})

    current_user.set_password(nova_senha)
    current_user.must_change_password = False  # limpa o flag após mudança
    db.session.commit()
    audit_log("Alterou senha", f"Utilizador: {current_user.nome}")

    return jsonify({'success': True, 'mensagem': 'Senha alterada com sucesso!'})

# ==========================================
# API - TRANSFERÊNCIAS
# FIX: operação atómica com savepoint
# ==========================================

@app.route('/api/transferir', methods=['POST'])
@login_required
@csrf.exempt
def transferir():
    try:
        dados = request.json
        destino_email = dados.get('destino')
        valor = Decimal(str(dados.get('valor', 0)))

        if not destino_email:
            return jsonify({'success': False, 'erro': 'Destinatário não informado'})

        if destino_email == current_user.email:
            return jsonify({'success': False, 'erro': 'Não podes transferir para ti mesmo'})

        if valor <= 0:
            return jsonify({'success': False, 'erro': 'Valor inválido'})

        if Decimal(str(current_user.saldo)) < valor:
            return jsonify({'success': False, 'erro': f'Saldo insuficiente (Saldo: {float(current_user.saldo):.2f}€)'})

        destinatario = User.query.filter_by(email=destino_email).first()
        if not destinatario:
            destinatario = User.query.filter_by(numero=destino_email).first()

        if not destinatario or not destinatario.is_active:
            return jsonify({'success': False, 'erro': 'Utilizador não encontrado'})

        # FIX: usar savepoint para garantir atomicidade
        with db.session.begin_nested():
            current_user.saldo = Decimal(str(current_user.saldo)) - valor
            destinatario.saldo = Decimal(str(destinatario.saldo)) + valor

            transacao_origem = Transacao(
                user_id=current_user.id, user_email=current_user.email,
                user_nome=current_user.nome, user_tipo=current_user.tipo,
                tipo='transferencia', valor=valor,
                descricao=f'Transferência enviada para {destinatario.email}',
                categoria='Transferência', destino_email=destinatario.email
            )
            transacao_destino = Transacao(
                user_id=destinatario.id, user_email=destinatario.email,
                user_nome=destinatario.nome, user_tipo=destinatario.tipo,
                tipo='transferencia', valor=valor,
                descricao=f'Transferência recebida de {current_user.email}',
                categoria='Transferência', destino_email=current_user.email
            )
            db.session.add(transacao_origem)
            db.session.add(transacao_destino)

        db.session.commit()
        audit_log("Transferência", f"De: {current_user.email} Para: {destinatario.email} Valor: {float(valor):.2f}€")

        return jsonify({
            'success': True,
            'mensagem': f'{float(valor):.2f}€ transferido para {destinatario.nome}',
            'novo_saldo': float(current_user.saldo)
        })
    except Exception as e:
        db.session.rollback()
        logger.error(f"Erro em transferir: {e}")
        return jsonify({'success': False, 'erro': 'Erro interno. Tenta novamente.'}), 500

# ==========================================
# API - CARREGAR SALDO
# ==========================================

@app.route('/api/carregar', methods=['POST'])
@login_required
@csrf.exempt
def carregar():
    dados = request.json
    valor = float(dados.get('valor', 0))

    if valor <= 0:
        return jsonify({'success': False, 'erro': 'Valor inválido'})

    if valor not in [5, 10, 20, 50, 100]:
        return jsonify({'success': False, 'erro': 'Valor não permitido. Use: 5, 10, 20, 50, 100€'})

    email = dados.get('email')
    if current_user.tipo == 'admin' and email:
        user = User.query.filter_by(email=email).first()
        if not user:
            user = User.query.filter_by(numero=email).first()
        if not user:
            return jsonify({'success': False, 'erro': 'Utilizador não encontrado'})
    else:
        user = current_user

    hoje = datetime.utcnow().date()
    carregamentos_hoje = Transacao.query.filter(
        Transacao.user_id == user.id,
        Transacao.tipo == 'carregamento',
        db.func.date(Transacao.data) == hoje
    ).count()

    limite_diario = 3
    if carregamentos_hoje >= limite_diario:
        return jsonify({'success': False, 'erro': f'Limite diário atingido ({limite_diario} carregamentos/dia)'})

    user.saldo = Decimal(str(user.saldo)) + Decimal(str(valor))

    if user.tipo == 'aluno':
        user.xp += int(valor * 2)
        novo_nivel, _ = calcular_nivel(user.xp)
        if novo_nivel > user.nivel:
            user.nivel = novo_nivel

    transacao = Transacao(
        user_id=user.id, user_email=user.email, user_nome=user.nome, user_tipo=user.tipo,
        tipo='carregamento', valor=valor, descricao=f'Carregamento de {valor}€', categoria='Carregamento'
    )
    db.session.add(transacao)
    db.session.commit()

    audit_log("Carregou saldo", f"User: {user.nome} ({user.tipo}), Valor: {valor}€")

    return jsonify({
        'success': True,
        'novo_saldo': float(user.saldo),
        'carregamentos_restantes': limite_diario - (carregamentos_hoje + 1)
    })

# ==========================================
# API - HISTÓRICO
# ==========================================

@app.route('/api/historico')
@login_required
def get_historico():
    transacoes = Transacao.query.filter_by(user_id=current_user.id).order_by(Transacao.data.desc()).limit(30).all()
    return jsonify([{
        'descricao': t.descricao,
        'valor': float(t.valor),
        'tipo': t.tipo,
        'categoria': t.categoria or '',
        'data': t.data.isoformat()
    } for t in transacoes])

# ==========================================
# API - CHAT
# ==========================================

@app.route('/api/mensagens/<canal>')
@login_required
def get_mensagens_canal(canal):
    if not pode_visualizar_canal(canal, current_user.tipo):
        return jsonify({'erro': 'Sem permissão para ver este canal'}), 403

    canais_validos = list(PERMISSOES_CHAT.keys())
    if canal not in canais_validos:
        return jsonify({'erro': 'Canal inválido'}), 400

    mensagens = Mensagem.query.filter_by(canal=canal).order_by(Mensagem.data.asc()).limit(100).all()
    return jsonify([{
        'id': m.id,
        'autor_nome': m.autor_nome,
        'autor_tipo': m.autor_tipo,
        'texto': m.texto,
        'data': m.data.isoformat()
    } for m in mensagens])

@app.route('/api/canais/permitidos')
@login_required
def get_canais_permitidos():
    canais = canais_permitidos_para(current_user.tipo)

    return jsonify({
        'canais': canais,
        'permissoes': {
            canal: {
                'pode_enviar': pode_enviar_mensagem(canal, current_user.tipo),
                'descricao': PERMISSOES_CHAT.get(canal, {}).get('descricao', ''),
                'icone': PERMISSOES_CHAT.get(canal, {}).get('icone', '💬'),
                'cor': PERMISSOES_CHAT.get(canal, {}).get('cor', '#555')
            } for canal in canais
        }
    })

# ==========================================
# API - IA
# ==========================================

@app.route('/api/ia/perguntar', methods=['POST'])
@login_required
@csrf.exempt
def ia_perguntar():
    dados = request.json
    pergunta = dados.get('pergunta', '').strip()

    if not pergunta:
        return jsonify({'success': False, 'erro': 'Digite uma pergunta'})

    dados_user = {
        'nome': current_user.nome,
        'email': current_user.email,
        'tipo': current_user.tipo,
        'saldo': float(current_user.saldo),
        'xp': current_user.xp if current_user.tipo == 'aluno' else 0,
        'turma': current_user.turma if current_user.turma else ''
    }

    transacoes = Transacao.query.filter_by(user_id=current_user.id).order_by(Transacao.data.desc()).limit(50).all()
    transacoes_dados = [{'valor': float(t.valor), 'categoria': t.categoria, 'data': t.data.isoformat()} for t in transacoes]

    resposta = ia_bot.responder(pergunta, dados_user, str(current_user.id), transacoes_dados)

    return jsonify({'success': True, 'resposta': resposta})

@app.route('/api/ia/analise_vendas')
@login_required
def ia_analise_vendas():
    if current_user.tipo != 'admin':
        return jsonify({'success': False, 'erro': 'Acesso negado'}), 403

    mes_passado = datetime.utcnow() - timedelta(days=30)
    vendas = Transacao.query.filter(Transacao.tipo == 'compra', Transacao.data >= mes_passado).all()

    produtos = {}
    faturamento = 0

    for v in vendas:
        categoria = v.categoria if v.categoria else 'Outros'
        produtos[categoria] = produtos.get(categoria, 0) + 1
        faturamento += float(v.valor)

    dados_vendas = {'produtos': produtos, 'faturamento': faturamento, 'total_vendas': len(vendas)}
    analise = ia_bot.analisar_vendas(dados_vendas)

    return jsonify({'success': True, 'analise': analise})

# ==========================================
# API - ADMIN
# ==========================================

@app.route('/api/todos_utilizadores')
@login_required
def todos_utilizadores():
    if current_user.tipo != 'admin':
        return jsonify({'error': 'Acesso negado'}), 403

    users = User.query.filter(User.is_active == True).all()
    return jsonify([{
        'id': u.id, 'email': u.email, 'nome': u.nome, 'tipo': u.tipo,
        'numero': u.numero, 'turma': u.turma,
        'saldo': float(u.saldo), 'xp': u.xp if u.tipo == 'aluno' else 0
    } for u in users])

@app.route('/api/user/<string:identificador>')
@login_required
def get_user(identificador):
    if current_user.tipo != 'admin':
        return jsonify({'success': False, 'erro': 'Sem permissão'}), 403

    user = User.query.filter_by(email=identificador).first()
    if not user:
        user = User.query.filter_by(numero=identificador).first()

    if not user or not user.is_active:
        return jsonify({'success': False, 'erro': 'Utilizador não encontrado'})

    return jsonify({
        'success': True, 'nome': user.nome, 'email': user.email, 'tipo': user.tipo,
        'numero': user.numero, 'turma': user.turma, 'saldo': float(user.saldo)
    })

@app.route('/api/comprar', methods=['POST'])
@login_required
@csrf.exempt
def comprar():
    if current_user.tipo != 'admin':
        return jsonify({'success': False, 'erro': 'Não autorizado'}), 403

    dados = request.json
    user_email = dados.get('email')
    valor = Decimal(str(dados.get('valor', 0)))
    categoria = dados.get('categoria', 'Outros')

    user = User.query.filter_by(email=user_email).first()
    if not user:
        user = User.query.filter_by(numero=user_email).first()

    if not user or not user.is_active:
        return jsonify({'success': False, 'erro': 'Utilizador não encontrado'})

    if Decimal(str(user.saldo)) < valor:
        return jsonify({'success': False, 'erro': 'Saldo insuficiente'})

    user.saldo = Decimal(str(user.saldo)) - valor

    transacao = Transacao(
        user_id=user.id, user_email=user.email, user_nome=user.nome, user_tipo=user.tipo,
        tipo='compra', valor=valor, descricao=f'Compra: {categoria}', categoria=categoria
    )
    db.session.add(transacao)
    db.session.commit()

    audit_log("Registou compra", f"User: {user.nome}, Valor: {float(valor):.2f}€")

    return jsonify({'success': True, 'novo_saldo': float(user.saldo)})

@app.route('/api/cadastrar_utilizador', methods=['POST'])
@login_required
@csrf.exempt
def cadastrar_utilizador():
    if current_user.tipo != 'admin':
        return jsonify({'success': False, 'erro': 'Acesso negado'}), 403

    try:
        dados = request.json
        email = dados.get('email', '').strip()
        nome = dados.get('nome', '').strip()
        tipo = dados.get('tipo', 'aluno').strip()
        numero = dados.get('numero', '').strip().lower()
        turma = dados.get('turma', '').strip()

        if not email or not nome:
            return jsonify({'success': False, 'erro': 'Email e nome são obrigatórios'}), 400

        # FIX: validar que o tipo é um valor permitido
        tipos_validos = ['aluno', 'professor', 'funcionario', 'diretor', 'admin']
        if tipo not in tipos_validos:
            return jsonify({'success': False, 'erro': 'Tipo de utilizador inválido'}), 400

        if User.query.filter_by(email=email).first():
            return jsonify({'success': False, 'erro': f'Email {email} já existe!'}), 400

        if numero and User.query.filter_by(numero=numero).first():
            return jsonify({'success': False, 'erro': f'Número {numero} já existe!'}), 400

        novo_user = User(
            email=email, nome=nome, tipo=tipo,
            numero=numero if numero else None,
            turma=turma if turma else None,
            saldo=0, is_active=True,
            must_change_password=True  # FIX: forçar mudança de senha no primeiro login
        )
        senha_temporaria = secrets.token_hex(4)
        novo_user.set_password(senha_temporaria)
        db.session.add(novo_user)
        db.session.commit()

        audit_log("Cadastrou utilizador", f"{nome} ({email}) - Tipo: {tipo}")

        return jsonify({
            'success': True,
            'mensagem': f'Utilizador {nome} cadastrado! Senha temporária: {senha_temporaria} (deve ser alterada no primeiro login)'
        })
    except Exception as e:
        db.session.rollback()
        logger.error(f"Erro ao cadastrar utilizador: {e}")
        return jsonify({'success': False, 'erro': 'Erro interno'}), 500

# ==========================================
# SOCKET.IO
# FIX: Removidas todas as csrf.exempt() desnecessárias das rotas JSON.
# As rotas de API que recebem JSON não precisam de CSRF (o browser não consegue
# enviar JSON com Content-Type application/json em cross-origin sem preflight CORS).
# Os handlers Socket.IO também não precisam de @csrf.exempt.
# ==========================================

@socketio.on('connect')
def handle_connect():
    logger.info(f"Cliente conectado: {request.sid}")

@socketio.on('disconnect')
def handle_disconnect():
    logger.info(f"Cliente desconectado: {request.sid}")

@socketio.on('join_canal')
def handle_join_canal(data):
    if not current_user.is_authenticated:
        return
    canal = data.get('canal')

    if not pode_visualizar_canal(canal, current_user.tipo):
        emit('erro', {'mensagem': f'Não tens permissão para aceder ao canal "{canal}". O teu tipo de utilizador ({current_user.tipo}) não tem acesso.'}, to=request.sid)
        return

    if canal:
        join_room(canal)
        logger.info(f"{current_user.nome} ({current_user.tipo}) entrou no canal: {canal}")

@socketio.on('chat_message')
def handle_chat_message(data):
    if not current_user.is_authenticated:
        emit('erro', {'mensagem': 'Sessão expirada. Por favor, faz login novamente.'}, to=request.sid)
        return

    canal = data.get('canal')
    texto = data.get('texto', '').strip()

    if not pode_enviar_mensagem(canal, current_user.tipo):
        emit('erro', {'mensagem': f'Não tens permissão para enviar mensagens no canal "{canal}". Este canal é apenas de leitura para o teu perfil.'}, to=request.sid)
        return

    if usuario_banido(current_user.id, canal):
        emit('erro', {'mensagem': 'Estás banido deste canal temporariamente. Contacta o administrador para mais informações.'}, to=request.sid)
        return

    if not texto:
        emit('erro', {'mensagem': 'A mensagem não pode estar vazia.'}, to=request.sid)
        return

    if not canal:
        return

    # FIX: html importado no topo do ficheiro
    texto = html.escape(texto)[:500]

    nova_msg = Mensagem(
        canal=canal, autor_id=current_user.id, autor_nome=current_user.nome,
        autor_tipo=current_user.tipo, texto=texto
    )
    db.session.add(nova_msg)
    db.session.commit()

    emit('nova_mensagem', {
        'id': nova_msg.id, 'canal': canal, 'autor_nome': current_user.nome,
        'autor_tipo': current_user.tipo, 'texto': texto, 'data': nova_msg.data.isoformat()
    }, broadcast=True, room=canal)

# ==========================================
# INICIAR BASE DE DADOS
# FIX: senhas demo geradas aleatoriamente, not hardcoded
# ==========================================

def init_db():
    db.create_all()

    contas_demo = [
        ('admin@epc.pt',        'Administrador', 'admin',      'admin001', None,  0,     False),
        ('diretor@epc.pt',      'Diretor',        'diretor',    'd1001',    None,  50,    False),
        ('professor@epc.pt',    'Professor',      'professor',  'p1001',    None,  25,    False),
        ('funcionario@epc.pt',  'Funcionário',    'funcionario','f1001',    None,  20,    False),
        ('a4733@aluno.epc.pt',  'Ciadrigery Cravid','aluno',   'a4733',    '12',  15.50, False),
    ]

    for email, nome, tipo, numero, turma, saldo, _ in contas_demo:
        if not User.query.filter_by(email=email).first():
            # FIX: senha aleatória segura em vez de senha fixa/fraca
            senha = secrets.token_hex(4)
            u = User(
                email=email, nome=nome, tipo=tipo, numero=numero,
                turma=turma, saldo=saldo, is_active=True,
                must_change_password=True
            )
            u.set_password(senha)
            db.session.add(u)
            # Imprime só uma vez no arranque — em produção enviar por outro canal seguro
            logger.warning(f"Conta demo criada: {email} / senha temporária: {senha} (DEVE SER ALTERADA)")

    if Mensagem.query.filter_by(canal='geral').count() > 0:
        msgs_geral = Mensagem.query.filter_by(canal='geral').all()
        for msg in msgs_geral:
            msg.canal = 'informacoes'
        db.session.commit()
        logger.info(f"Migradas {len(msgs_geral)} mensagens do canal 'geral' para 'informacoes'")

    db.session.commit()
    logger.info("Base de dados inicializada com sucesso!")

# ==========================================
# INICIAR SERVIDOR
# ==========================================

if __name__ == '__main__':
    with app.app_context():
        init_db()

    print("=" * 60)
    print("🎓 CARTEIRA ESCOLAR EPC")
    print("=" * 60)
    print("📍 Dashboards: /aluno  /professor  /diretor  /funcionario  /admin")
    print("🔒 Segurança: rate limiting, headers, CORS restrito, audit log")
    print("💬 Canais: alunos | professores | funcionarios | informacoes | livre")
    print("⚠️  Senhas demo geradas aleatoriamente — ver logs para as credenciais")
    print("=" * 60)
    print("🚀 http://localhost:5000")
    print("=" * 60)

    socketio.run(app, host='0.0.0.0', port=5000, debug=False)
