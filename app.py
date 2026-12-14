from flask import Flask, render_template, request, redirect, url_for, flash, abort
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect, CSRFError
import resend
from models import db, Usuario, Carona, Reserva, Avaliacao
from datetime import datetime, timedelta
from dotenv import load_dotenv
import os
import secrets
from urllib.parse import urlparse
from markupsafe import escape
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix
from PIL import Image

load_dotenv()

EM_PRODUCAO = bool(os.getenv('RENDER'))  # o Render define RENDER=true

app = Flask(__name__)
# Confia só no IP (X-Forwarded-For) e no protocolo (X-Forwarded-Proto) do proxy do Render.
# O X-Forwarded-Host NÃO é usado: pode ser forjado pelo cliente.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

SECRET_KEY = os.getenv('SECRET_KEY')
if not SECRET_KEY:
    if EM_PRODUCAO:
        raise RuntimeError('SECRET_KEY não definida. Configura-a nas variáveis de ambiente do Render.')
    SECRET_KEY = secrets.token_hex(32)  # só para desenvolvimento local (sessões perdem-se ao reiniciar)
app.config['SECRET_KEY'] = SECRET_KEY

# Proteção CSRF em todos os POST. O token vale enquanto durar a sessão
# (sem prazo próprio), para não falhar em formulários deixados abertos.
app.config['WTF_CSRF_TIME_LIMIT'] = None
csrf = CSRFProtect(app)

# URL pública fixa para links enviados por email (nunca derivada do pedido).
# O Render define RENDER_EXTERNAL_URL automaticamente.
APP_BASE_URL = (os.getenv('APP_BASE_URL') or os.getenv('RENDER_EXTERNAL_URL')
                or 'http://127.0.0.1:5000').rstrip('/')

database_url = os.getenv('DATABASE_URL', 'sqlite:///ondago.db')
if database_url.startswith('postgres://'):
    database_url = database_url.replace('postgres://', 'postgresql://', 1)
app.config['SQLALCHEMY_DATABASE_URI'] = database_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
_engine_opts = {'pool_pre_ping': True, 'pool_recycle': 300}
if database_url.startswith('postgresql://'):
    _engine_opts['connect_args'] = {'sslmode': 'require'}
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = _engine_opts
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024

RESEND_API_KEY = os.getenv('RESEND_API_KEY')

UPLOAD_FOLDER = os.path.join('static', 'uploads')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

db.init_app(app)
with app.app_context():
    db.create_all()

# Rate limiting — protege contra ataques de força bruta
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["200 per day", "50 per hour"]
)

# Cookie de sessão: só por HTTPS em produção, inacessível a JavaScript,
# e não enviado em pedidos POST vindos de outros sites.
app.config.update(
    SESSION_COOKIE_SECURE=EM_PRODUCAO,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
)

# 'unsafe-inline' é necessário enquanto os templates usarem <style>, style="",
# <script> e onclick inline. As fontes vêm do Google Fonts (base.html).
CSP = '; '.join([
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline'",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

@app.after_request
def headers_seguranca(resp):
    resp.headers['Content-Security-Policy'] = CSP
    resp.headers['X-Frame-Options'] = 'DENY'
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    if EM_PRODUCAO:  # só faz sentido (e só é seguro activar) com HTTPS
        resp.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    return resp

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Faz login para continuar.'

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

TOKEN_VERIFICACAO_VALIDADE = 24 * 3600  # segundos

def _serializer_verificacao():
    # Criado a cada uso para apanhar a SECRET_KEY actual da configuração
    return URLSafeTimedSerializer(app.config['SECRET_KEY'], salt='verificar-email')

def enviar_email_verificacao(usuario):
    resend.api_key = RESEND_API_KEY
    # Token assinado e com data; o nonce torna cada link único, por isso pedir
    # um novo link invalida o anterior (só o último guardado na BD é aceite).
    token = _serializer_verificacao().dumps({'id': usuario.id, 'n': secrets.token_urlsafe(8)})
    usuario.token_verificacao = token
    db.session.commit()
    link = APP_BASE_URL + url_for('verificar_email', token=token)
    resend.Emails.send({
        "from": "OndaGo <onboarding@resend.dev>",
        "to": usuario.email,
        "subject": "Confirma o teu email - OndaGo",
        "html": (f'<p>Clica no link para activar a tua conta:</p><a href="{link}">Activar conta</a>'
                 '<p>O link é válido durante 24 horas.</p>')
    })

def enviar_email_cancelamento(nome, email, viagem):
    """Avisa um passageiro de que a barca foi cancelada. `viagem` é um dict com
    id, origem, destino, data e hora (a barca já foi apagada quando isto corre).
    Um erro do Resend não impede o cancelamento: fica só registado no log."""
    resend.api_key = RESEND_API_KEY
    # Origem e destino são texto do utilizador: escapar antes de pôr no HTML
    rota = f'{escape(viagem["origem"])} → {escape(viagem["destino"])}'
    try:
        resend.Emails.send({
            "from": "OndaGo <onboarding@resend.dev>",
            "to": email,
            "subject": "A tua barca foi cancelada - OndaGo",
            "html": (f'<p>Olá {escape(nome)},</p>'
                     f'<p>A barca <strong>{rota}</strong> de {escape(viagem["data"])} '
                     f'às {escape(viagem["hora"])} foi cancelada pelo motorista.</p>'
                     f'<p>Procura outra barca em <a href="{APP_BASE_URL}">OndaGo</a>.</p>')
        })
    except Exception:
        app.logger.exception('Falha ao enviar aviso de cancelamento da carona %s', viagem['id'])

FOTO_MAX_PIXELS = 25_000_000  # ~5000x5000; acima disto recusa (protecção contra decompression bomb)

def salvar_foto(ficheiro, usuario_id):
    """Grava a foto de perfil como JPEG 200x200 máx. Devolve o nome do ficheiro,
    ou None se o ficheiro não for uma imagem válida ou for grande demais."""
    filename = f"user_{usuario_id}.jpg"
    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    try:
        with Image.open(ficheiro) as img:              # só lê o cabeçalho
            if img.width * img.height > FOTO_MAX_PIXELS:
                return None
            img.draft('RGB', (400, 400))               # JPEG: descodifica já reduzido
            img.thumbnail((200, 200))                  # reduz ANTES de converter (menos memória)
            img.convert('RGB').save(filepath, 'JPEG', quality=85)
        return filename
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None

@login_manager.user_loader
def load_user(user_id):
    return Usuario.query.get(int(user_id))

@app.context_processor
def utility_processor():
    def media_avaliacoes(usuario_id, tipo):
        avals = Avaliacao.query.filter_by(avaliado_id=usuario_id, tipo=tipo).all()
        if not avals:
            return None
        return round(sum(a.nota for a in avals) / len(avals), 1)

    def total_avaliacoes(usuario_id, tipo):
        return Avaliacao.query.filter_by(avaliado_id=usuario_id, tipo=tipo).count()

    return dict(media_avaliacoes=media_avaliacoes, total_avaliacoes=total_avaliacoes)

@app.route('/')
def index():
    caronas = Carona.query.all()
    activas = [c for c in caronas if not c.expirada]
    return render_template('index.html', caronas=activas)

@app.route('/registro', methods=['GET', 'POST'])
@limiter.limit("5 per minute")
def registro():
    if request.method == 'POST':
        nome     = request.form.get('nome', '').strip()
        email    = request.form.get('email', '').strip().lower()
        telefone = request.form.get('telefone', '').strip()
        nivel    = request.form.get('nivel', 'Iniciante')
        senha    = request.form.get('senha', '')

        if len(nome) < 2:
            flash('Nome invalido.', 'erro')
            return redirect(url_for('registro'))
        if len(senha) < 8:
            flash('A senha deve ter pelo menos 8 caracteres.', 'erro')
            return redirect(url_for('registro'))
        if Usuario.query.filter_by(email=email).first():
            flash('Este email ja esta registado.', 'erro')
            return redirect(url_for('registro'))

        usuario = Usuario(nome=nome, email=email, telefone=telefone, nivel=nivel)
        usuario.set_senha(senha)
        db.session.add(usuario)
        db.session.commit()
        enviar_email_verificacao(usuario)
        return render_template('verificar_email.html', email=usuario.email)

    return render_template('registro.html')

@app.route('/verificar-email/<token>')
def verificar_email(token):
    try:
        dados = _serializer_verificacao().loads(token, max_age=TOKEN_VERIFICACAO_VALIDADE)
    except SignatureExpired:
        flash('O link de verificação expirou. Entra com o teu email e senha para pedir um novo.', 'erro')
        return redirect(url_for('login'))
    except BadSignature:
        dados = None

    usuario = db.session.get(Usuario, dados.get('id')) if isinstance(dados, dict) else None
    # Uso único: o token tem de ser o último enviado (é apagado após a verificação)
    if not usuario or not usuario.token_verificacao or \
            not secrets.compare_digest(usuario.token_verificacao, token):
        flash('Link de verificacao invalido ou expirado.', 'erro')
        return redirect(url_for('login'))

    usuario.email_verificado = True
    usuario.token_verificacao = None
    db.session.commit()
    # Sem login automático: quem tiver o link não ganha sessão, tem de saber a senha.
    flash('Email confirmado! Já podes entrar.', 'sucesso')
    return redirect(url_for('login'))

def _email_do_formulario():
    """Chave do rate limit por destinatário (e não só por IP)."""
    return 'reenvio:' + request.form.get('email', '').strip().lower()

@app.route('/reenviar_verificacao', methods=['POST'])
@limiter.limit("5 per minute")
@limiter.limit("3 per hour", key_func=_email_do_formulario)
def reenviar_verificacao():
    email = request.form.get('email', '').strip().lower()
    usuario = Usuario.query.filter_by(email=email).first()

    if usuario and not usuario.email_verificado:
        enviar_email_verificacao(usuario)

    # Mesma resposta quer a conta exista ou não (não revela quem está registado)
    flash('Se existir uma conta por verificar com este email, enviámos um novo link.', 'sucesso')
    return render_template('verificar_email.html', email=email)

@app.route('/login', methods=['GET', 'POST'])
@limiter.limit("10 per minute")
def login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        senha = request.form.get('senha', '')
        usuario = Usuario.query.filter_by(email=email).first()

        if usuario and usuario.check_senha(senha):
            if not usuario.email_verificado:
                flash('Verifica o teu email primeiro.', 'erro')
                return render_template('verificar_email.html', email=usuario.email)
            login_user(usuario)
            return redirect(url_for('index'))
        flash('Email ou senha incorretos.', 'erro')

    return render_template('login.html')

@app.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

@app.errorhandler(CSRFError)
def erro_csrf(e):
    flash('O formulário expirou ou é inválido. Tenta outra vez.', 'erro')
    destino = request.referrer
    # Só volta à página anterior se for do próprio site (evita redireccionamento aberto)
    if not destino or urlparse(destino).netloc != request.host:
        destino = url_for('index')
    return redirect(destino)

@app.route('/nova', methods=['GET', 'POST'])
@login_required
def nova_carona():
    if request.method == 'POST':
        saida_imediata = request.form.get('saida_imediata') == 'on'

        if saida_imediata:
            now = datetime.now()
            data_formatada = now.strftime("%d/%m/%Y")
            hora_formatada = now.strftime("%H:%M")
        else:
            data_raw = request.form.get('data', '')
            hora_raw = request.form.get('hora', '00:00')
            try:
                dt = datetime.strptime(f"{data_raw} {hora_raw}", "%Y-%m-%d %H:%M")
                if dt < datetime.now() - timedelta(minutes=30):
                    flash('A data e hora nao podem ser mais de 30 minutos no passado.', 'erro')
                    return redirect(url_for('nova_carona'))
            except ValueError:
                flash('Data ou hora invalida.', 'erro')
                return redirect(url_for('nova_carona'))
            data_formatada = dt.strftime("%d/%m/%Y")
            hora_formatada = hora_raw

        try:
            vagas = int(request.form.get('vagas', 1))
        except (TypeError, ValueError):
            vagas = None
        if vagas is None or vagas < 1 or vagas > 8:
            flash('Numero de vagas invalido. Escolhe um valor entre 1 e 8.', 'erro')
            return redirect(url_for('nova_carona'))

        carona = Carona(
            motorista_id   = current_user.id,
            ponto_partida  = request.form.get('origem', '').strip(),
            destino        = request.form.get('destino', '').strip(),
            data           = data_formatada,
            hora           = hora_formatada,
            vagas_totais   = vagas,
            tipo_prancha   = request.form.get('prancha', 'Qualquer'),
            saida_imediata = saida_imediata
        )
        db.session.add(carona)
        db.session.commit()
        return redirect(url_for('index'))

    return render_template('nova_carona.html')

@app.route('/reservar/<int:carona_id>', methods=['GET', 'POST'])
@login_required
def reservar(carona_id):
    carona = Carona.query.get_or_404(carona_id)
    # Só o motorista e quem tem reserva vêem telefone e nomes completos
    participa = (carona.motorista_id == current_user.id or
                 any(r.usuario_id == current_user.id for r in carona.reservas))
    if carona.expirada and not participa:
        abort(404)

    if request.method == 'POST':
        ja_reservou = Reserva.query.filter_by(
            carona_id=carona_id,
            usuario_id=current_user.id
        ).first()

        if ja_reservou:
            flash('Ja tens reserva nesta barca.', 'erro')
        elif carona.lotado:
            flash('Barca lotada!', 'erro')
        elif carona.motorista_id == current_user.id:
            flash('Nao podes reservar a tua propria barca.', 'erro')
        elif carona.expirada:
            flash('Esta barca ja expirou.', 'erro')
        else:
            reserva = Reserva(carona_id=carona_id, usuario_id=current_user.id)
            db.session.add(reserva)
            db.session.commit()
            flash('Reserva feita com sucesso! Já podes ver o contacto do motorista.', 'sucesso')
            return redirect(url_for('reservar', carona_id=carona_id))

    return render_template('reservar.html', carona=carona, participa=participa)

@app.route('/cancelar_reserva/<int:reserva_id>', methods=['POST'])
@login_required
def cancelar_reserva(reserva_id):
    reserva = Reserva.query.get_or_404(reserva_id)

    if reserva.usuario_id != current_user.id:
        flash('Nao tens permissao para cancelar esta reserva.', 'erro')
        return redirect(url_for('minha_conta'))

    if reserva.carona.expirada:
        flash('Nao podes cancelar uma carona ja realizada.', 'erro')
        return redirect(url_for('minha_conta'))

    db.session.delete(reserva)
    db.session.commit()
    flash('Reserva cancelada com sucesso.', 'sucesso')
    return redirect(url_for('minha_conta'))

@app.route('/editar_carona/<int:carona_id>', methods=['GET', 'POST'])
@login_required
def editar_carona(carona_id):
    carona = Carona.query.get_or_404(carona_id)

    if carona.motorista_id != current_user.id:
        flash('Nao tens permissao para editar esta barca.', 'erro')
        return redirect(url_for('minha_conta'))

    if carona.expirada:
        flash('Nao podes editar uma carona ja realizada.', 'erro')
        return redirect(url_for('minha_conta'))

    if request.method == 'POST':
        try:
            novas_vagas = int(request.form.get('vagas', 1))
        except (TypeError, ValueError):
            novas_vagas = None
        if novas_vagas is None or novas_vagas < 1 or novas_vagas > 8:
            flash('Numero de vagas invalido. Escolhe um valor entre 1 e 8.', 'erro')
            return redirect(url_for('editar_carona', carona_id=carona_id))

        if novas_vagas < len(carona.reservas):
            flash(f'Ja tens {len(carona.reservas)} reservas. Nao podes reduzir abaixo disso.', 'erro')
            return redirect(url_for('editar_carona', carona_id=carona_id))

        data_raw = request.form.get('data', '')
        hora_raw = request.form.get('hora', '00:00')
        try:
            dt = datetime.strptime(f"{data_raw} {hora_raw}", "%Y-%m-%d %H:%M")
            if dt < datetime.now() - timedelta(minutes=30):
                flash('A data e hora nao podem ser mais de 30 minutos no passado.', 'erro')
                return redirect(url_for('editar_carona', carona_id=carona_id))
        except ValueError:
            flash('Data ou hora invalida.', 'erro')
            return redirect(url_for('editar_carona', carona_id=carona_id))

        carona.ponto_partida = request.form.get('origem', '').strip()
        carona.destino       = request.form.get('destino', '').strip()
        carona.data          = dt.strftime("%d/%m/%Y")
        carona.hora          = hora_raw
        carona.vagas_totais  = novas_vagas
        carona.tipo_prancha  = request.form.get('prancha', 'Qualquer')

        db.session.commit()
        flash('Barca actualizada!', 'sucesso')
        return redirect(url_for('minha_conta'))

    return render_template('editar_carona.html', carona=carona)

@app.route('/cancelar_carona/<int:carona_id>', methods=['POST'])
@login_required
def cancelar_carona(carona_id):
    carona = Carona.query.get_or_404(carona_id)

    if carona.motorista_id != current_user.id:
        flash('Nao tens permissao para cancelar esta barca.', 'erro')
        return redirect(url_for('minha_conta'))

    # Barcas realizadas podem ter avaliações ligadas: não se apagam
    if carona.expirada:
        flash('Nao podes cancelar uma barca ja realizada.', 'erro')
        return redirect(url_for('minha_conta'))

    # Guardar quem avisar (e os dados da viagem) antes de apagar
    passageiros = [(r.passageiro.nome, r.passageiro.email) for r in carona.reservas]
    viagem = {'id': carona.id, 'origem': carona.ponto_partida, 'destino': carona.destino,
              'data': carona.data, 'hora': carona.hora}

    Reserva.query.filter_by(carona_id=carona.id).delete()
    db.session.delete(carona)
    db.session.commit()

    for nome, email in passageiros:
        enviar_email_cancelamento(nome, email, viagem)

    if passageiros:
        flash(f'Barca cancelada. Avisámos {len(passageiros)} passageiro(s) por email.', 'sucesso')
    else:
        flash('Barca cancelada.', 'sucesso')
    return redirect(url_for('minha_conta'))

@app.route('/editar_perfil', methods=['POST'])
@login_required
def editar_perfil():
    ficheiro = request.files.get('foto')
    if not ficheiro or not ficheiro.filename:
        return redirect(url_for('minha_conta'))

    filename = salvar_foto(ficheiro, current_user.id) if allowed_file(ficheiro.filename) else None
    if not filename:
        flash('Imagem inválida. Usa uma foto PNG, JPG ou WEBP até 5 MB.', 'erro')
        return redirect(url_for('minha_conta'))

    # Fotos antigas eram gravadas com a extensão original (user_<id>.png, ...)
    antiga = current_user.foto_url
    if antiga and antiga != filename and antiga == os.path.basename(antiga):
        try:
            os.remove(os.path.join(app.config['UPLOAD_FOLDER'], antiga))
        except OSError:
            pass

    current_user.foto_url = filename
    db.session.commit()
    flash('Foto actualizada com sucesso!', 'sucesso')
    return redirect(url_for('minha_conta'))

@app.route('/minha_conta')
@login_required
def minha_conta():
    minhas_caronas  = Carona.query.filter_by(motorista_id=current_user.id).all()
    minhas_reservas = Reserva.query.filter_by(usuario_id=current_user.id).all()
    avaliacoes_feitas = {
        a.carona_id for a in Avaliacao.query.filter_by(avaliador_id=current_user.id).all()
    }
    return render_template('minha_conta.html', caronas=minhas_caronas, reservas=minhas_reservas,
                           avaliacoes_feitas=avaliacoes_feitas)

@app.route('/avaliar/<int:carona_id>', methods=['GET', 'POST'])
@login_required
def avaliar(carona_id):
    carona = Carona.query.get_or_404(carona_id)

    if not carona.expirada:
        flash('So podes avaliar apos a carona ser realizada.', 'erro')
        return redirect(url_for('minha_conta'))

    if current_user.id == carona.motorista_id:
        pessoas_a_avaliar = [r.passageiro for r in carona.reservas]
        tipo = 'passageiro'
    else:
        reserva = Reserva.query.filter_by(
            carona_id=carona_id,
            usuario_id=current_user.id
        ).first()
        if not reserva:
            flash('Nao fizeste parte desta carona.', 'erro')
            return redirect(url_for('minha_conta'))
        pessoas_a_avaliar = [carona.motorista]
        tipo = 'motorista'

    ja_avaliou = Avaliacao.query.filter_by(
        avaliador_id=current_user.id,
        carona_id=carona_id
    ).first()
    if ja_avaliou:
        flash('Ja avaliaste esta carona.', 'erro')
        return redirect(url_for('minha_conta'))

    if request.method == 'POST':
        ja_avaliou_post = Avaliacao.query.filter_by(
            avaliador_id=current_user.id,
            carona_id=carona_id
        ).first()
        if not ja_avaliou_post:
            # Valida todas as notas antes de gravar qualquer avaliação
            notas = {}
            for pessoa in pessoas_a_avaliar:
                try:
                    nota = float(request.form.get(f'nota_{pessoa.id}', 5))
                except (TypeError, ValueError):
                    nota = None
                # "not (1 <= nota <= 5)" também rejeita nan e inf
                if nota is None or not (1.0 <= nota <= 5.0):
                    flash('Nota invalida. Escolhe um valor entre 1 e 5.', 'erro')
                    return redirect(url_for('avaliar', carona_id=carona_id))
                notas[pessoa.id] = nota

            for pessoa in pessoas_a_avaliar:
                nota = notas[pessoa.id]
                comentario = request.form.get(f'comentario_{pessoa.id}', '').strip()[:300]
                avaliacao = Avaliacao(
                    avaliador_id=current_user.id,
                    avaliado_id=pessoa.id,
                    carona_id=carona_id,
                    nota=nota,
                    comentario=comentario,
                    tipo=tipo
                )
                db.session.add(avaliacao)
        db.session.commit()
        flash('Avaliacao enviada! Obrigado.', 'sucesso')
        return redirect(url_for('minha_conta'))

    return render_template('avaliar.html', carona=carona, pessoas=pessoas_a_avaliar, tipo=tipo)

@app.route('/apagar_conta', methods=['POST'])
@login_required
def apagar_conta():
    senha = request.form.get('senha', '')
    if not current_user.check_senha(senha):
        flash('Senha incorrecta. A conta não foi apagada.', 'erro')
        return redirect(url_for('minha_conta'))
    usuario = Usuario.query.get(current_user.id)
    logout_user()
    db.session.delete(usuario)
    db.session.commit()
    flash('A tua conta foi apagada.', 'sucesso')
    return redirect(url_for('index'))

if __name__ == '__main__':
    app.run(debug=False)