import io
import os
import re

# A BD tem de ser escolhida ANTES de importar app.py: o Flask-SQLAlchemy cria a
# ligacao no db.init_app(), e mudar a config depois ja nao tem efeito. Sem isto,
# os testes corriam sobre instance/ondago.db e o drop_all() apagava a BD local.
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

import pytest
from datetime import datetime, timedelta
from PIL import Image

import resend

import app as app_module
from app import app as flask_app, limiter
from models import db, Usuario, Carona, Reserva, Avaliacao

# Emails "enviados" durante o teste actual (o Resend e simulado no fixture)
EMAILS_ENVIADOS = []


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def app(monkeypatch):
    """BD SQLite em memoria (definida no topo do ficheiro), limpa por teste.
    Para SQLite em memoria, o Flask-SQLAlchemy usa uma unica ligacao
    partilhada (StaticPool), por isso pedidos HTTP e queries dos asserts
    veem a mesma BD.
    O rate limiter e inicializado uma unica vez quando app.py e importado,
    por isso e preciso desliga-lo directamente no objecto. O envio de
    emails pelo Resend e substituido por uma funcao falsa, para os testes
    nao precisarem de API key nem enviarem emails reais."""
    flask_app.config.update({
        'TESTING': True,
        'SECRET_KEY': 'test-key-pytest',
        # CSRF desligado nos testes normais; os testes de CSRF ligam-no
        'WTF_CSRF_ENABLED': False,
    })
    limiter.enabled = False
    EMAILS_ENVIADOS.clear()
    monkeypatch.setattr(resend.Emails, 'send',
                        lambda params: EMAILS_ENVIADOS.append(params) or {'id': 'teste'})

    with flask_app.app_context():
        # Proteccao: nunca correr (nem fazer drop_all) sobre uma BD real
        assert str(db.engine.url) == 'sqlite:///:memory:', db.engine.url
        db.create_all()
        yield flask_app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


# ── Helpers ───────────────────────────────────────────────────────────────────

def amanha():
    return (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')


def registar(client, nome='Ana Surf', email='ana@teste.com',
             telefone='910000001', nivel='Iniciante', senha='senha1234'):
    """So regista — a conta fica por verificar e sem sessao iniciada."""
    return client.post('/registro', data={
        'nome': nome, 'email': email, 'telefone': telefone,
        'nivel': nivel, 'senha': senha,
    }, follow_redirects=True)


def verificar_email_de(client, email):
    """Simula o clique no link do email: visita /verificar-email/<token>."""
    usuario = Usuario.query.filter_by(email=email).first()
    return client.get(f'/verificar-email/{usuario.token_verificacao}', follow_redirects=True)


def registar_e_verificar(client, nome='Ana Surf', email='ana@teste.com',
                          telefone='910000001', nivel='Iniciante', senha='senha1234'):
    """Regista, confirma o email e faz login — fica com sessao iniciada.
    (Verificar o email nao inicia sessao sozinho; e preciso a senha.)"""
    registar(client, nome, email, telefone, nivel, senha)
    verificar_email_de(client, email)
    return fazer_login(client, email, senha)


def fazer_login(client, email, senha):
    return client.post('/login', data={'email': email, 'senha': senha},
                       follow_redirects=True)


def logout(client):
    client.post('/logout', follow_redirects=True)


def criar_barca(client, origem='Lagos', destino='Cordoama',
                hora='08:00', vagas=3, prancha='Qualquer', data=None):
    return client.post('/nova', data={
        'origem': origem, 'destino': destino,
        'data': data or amanha(), 'hora': hora,
        'vagas': vagas, 'prancha': prancha,
    }, follow_redirects=True)


# ── Testes ────────────────────────────────────────────────────────────────────

def test_registo_utilizador_novo(client):
    """Registo cria o utilizador na BD, por verificar e sem sessao iniciada."""
    r = registar(client)
    assert r.status_code == 200
    assert 'Verifica o teu email' in r.data.decode('utf-8')

    usuario = Usuario.query.filter_by(email='ana@teste.com').first()
    assert usuario is not None
    assert usuario.email_verificado is False
    assert usuario.token_verificacao is not None


def test_verificar_email_com_token_valido(client):
    """Visitar o link de verificacao confirma o email mas NAO inicia sessao."""
    registar(client)
    r = verificar_email_de(client, 'ana@teste.com')
    assert r.status_code == 200
    assert 'Email confirmado' in r.data.decode('utf-8')

    usuario = Usuario.query.filter_by(email='ana@teste.com').first()
    assert usuario.email_verificado is True
    assert usuario.token_verificacao is None

    r = client.get('/minha_conta', follow_redirects=False)
    assert r.status_code == 302
    assert '/login' in r.headers['Location']


def test_link_verificacao_ignora_x_forwarded_host(client):
    """O link do email usa APP_BASE_URL, mesmo que o pedido traga um
    X-Forwarded-Host forjado (protecao contra roubo de token)."""
    client.post('/registro', data={
        'nome': 'Ana Surf', 'email': 'ana@teste.com', 'telefone': '910000001',
        'nivel': 'Iniciante', 'senha': 'senha1234',
    }, headers={'X-Forwarded-Host': 'atacante.example'})

    assert len(EMAILS_ENVIADOS) == 1
    html = EMAILS_ENVIADOS[0]['html']
    assert 'atacante.example' not in html
    assert f'href="{app_module.APP_BASE_URL}/verificar-email/' in html


def test_verificar_email_token_adulterado(client):
    """Um token alterado e rejeitado e a conta continua por verificar."""
    registar(client)
    usuario = Usuario.query.filter_by(email='ana@teste.com').first()
    r = client.get(f'/verificar-email/{usuario.token_verificacao}x', follow_redirects=True)
    assert 'invalido' in r.data.decode('utf-8')
    assert Usuario.query.filter_by(email='ana@teste.com').first().email_verificado is False


def test_verificar_email_token_expirado(client, monkeypatch):
    """Um token fora do prazo e rejeitado com mensagem de expiracao."""
    registar(client)
    monkeypatch.setattr(app_module, 'TOKEN_VERIFICACAO_VALIDADE', -1)
    r = verificar_email_de(client, 'ana@teste.com')
    assert 'expirou' in r.data.decode('utf-8')
    assert Usuario.query.filter_by(email='ana@teste.com').first().email_verificado is False


def test_reenviar_invalida_link_anterior(client):
    """Pedir um novo link invalida o anterior; so o ultimo funciona."""
    registar(client)
    token_antigo = Usuario.query.filter_by(email='ana@teste.com').first().token_verificacao
    client.post('/reenviar_verificacao', data={'email': 'ana@teste.com'})

    r = client.get(f'/verificar-email/{token_antigo}', follow_redirects=True)
    assert 'invalido' in r.data.decode('utf-8')

    r = verificar_email_de(client, 'ana@teste.com')
    assert 'Email confirmado' in r.data.decode('utf-8')


def test_reenviar_mesma_resposta_para_email_desconhecido(client):
    """A resposta nao revela se o email existe, e nada e enviado."""
    r = client.post('/reenviar_verificacao', data={'email': 'ninguem@teste.com'})
    assert 'Se existir uma conta' in r.data.decode('utf-8')
    assert EMAILS_ENVIADOS == []


def test_reenviar_limitado_por_email(client):
    """Mais de 3 pedidos de reenvio por hora para o mesmo email sao bloqueados."""
    registar(client)
    limiter.enabled = True
    try:
        codigos = [client.post('/reenviar_verificacao',
                               data={'email': 'ana@teste.com'}).status_code
                   for _ in range(4)]
    finally:
        limiter.reset()
        limiter.enabled = False
    assert codigos == [200, 200, 200, 429]


def test_login_sem_verificar_email(client):
    """Login com credenciais correctas mas email nao verificado e bloqueado."""
    registar(client)
    r = fazer_login(client, 'ana@teste.com', 'senha1234')
    assert r.status_code == 200
    assert 'Verifica o teu email primeiro' in r.data.decode('utf-8')


def test_login_credenciais_correctas(client):
    """Login correcto (apos verificar o email) redireciona para o mural."""
    registar_e_verificar(client)
    logout(client)
    r = fazer_login(client, 'ana@teste.com', 'senha1234')
    assert r.status_code == 200
    assert 'Caronas para a queda' in r.data.decode('utf-8')


def test_login_credenciais_erradas(client):
    """Login falhado devolve HTTP 200 na pagina de login com mensagem de erro."""
    registar_e_verificar(client)
    logout(client)
    r = client.post('/login', data={
        'email': 'ana@teste.com',
        'senha': 'senha_errada',
    }, follow_redirects=False)
    assert r.status_code == 200
    assert 'incorretos' in r.data.decode('utf-8')


def test_criar_barca_data_futura(client):
    """Barca normal e criada com saida_imediata=False e dados correctos."""
    registar_e_verificar(client)
    criar_barca(client)
    carona = Carona.query.first()
    assert carona is not None
    assert carona.saida_imediata is False
    assert carona.destino == 'Cordoama'


def test_criar_barca_saida_imediata(client):
    """Saida Imediata cria barca sem data/hora no formulario e marca o campo."""
    registar_e_verificar(client)
    client.post('/nova', data={
        'origem': 'Lagos', 'destino': 'Arrifana',
        'vagas': 2, 'prancha': 'Shortboard',
        'saida_imediata': 'on',
    }, follow_redirects=True)
    carona = Carona.query.first()
    assert carona is not None
    assert carona.saida_imediata is True
    assert carona.hora != ''


def test_reservar_vaga(client):
    """Passageiro consegue reservar uma vaga numa barca de outro utilizador."""
    registar_e_verificar(client, nome='Motorista', email='motor@teste.com', senha='senha1234')
    criar_barca(client)
    logout(client)

    registar_e_verificar(client, nome='Passageiro', email='pass@teste.com', senha='senha1234')
    carona_id = Carona.query.first().id

    r = client.post(f'/reservar/{carona_id}', follow_redirects=True)
    assert r.status_code == 200
    assert Reserva.query.count() == 1


def test_contacto_so_visivel_para_participantes(client):
    """Quem nao participa nao ve o telefone nem os nomes completos;
    depois de reservar, ve o telefone do motorista."""
    registar_e_verificar(client, nome='Ana Motorista', email='motor@teste.com',
                         telefone='919999999')
    criar_barca(client)
    logout(client)
    registar_e_verificar(client, nome='Bruno Passageiro', email='pass@teste.com')
    carona_id = Carona.query.first().id
    client.post(f'/reservar/{carona_id}')
    logout(client)

    registar_e_verificar(client, nome='Carla Curiosa', email='curiosa@teste.com')
    pagina = client.get(f'/reservar/{carona_id}').data.decode('utf-8')
    assert '919999999' not in pagina
    assert 'Ana Motorista' not in pagina
    assert 'Bruno Passageiro' not in pagina

    r = client.post(f'/reservar/{carona_id}', follow_redirects=True)
    pagina = r.data.decode('utf-8')
    assert '919999999' in pagina
    assert 'Bruno Passageiro' in pagina


def test_barca_expirada_invisivel_para_quem_nao_participa(client):
    """Barca ja realizada devolve 404 a quem nao fez parte dela."""
    registar_e_verificar(client, nome='Motorista', email='motor@teste.com')
    criar_barca(client)
    carona = Carona.query.first()
    carona.data = (datetime.now() - timedelta(days=2)).strftime('%d/%m/%Y')
    db.session.commit()
    assert client.get(f'/reservar/{carona.id}').status_code == 200  # motorista ve
    logout(client)

    registar_e_verificar(client, nome='Outro', email='outro@teste.com')
    assert client.get(f'/reservar/{carona.id}').status_code == 404


def test_reservar_propria_barca(client):
    """Motorista nao pode reservar a sua propria barca — nenhuma reserva criada."""
    registar_e_verificar(client)
    criar_barca(client)
    carona_id = Carona.query.first().id

    client.post(f'/reservar/{carona_id}', follow_redirects=True)
    assert Reserva.query.count() == 0


def test_reservar_mesma_barca_duas_vezes(client):
    """Segunda tentativa de reserva na mesma barca e ignorada."""
    registar_e_verificar(client, nome='Motorista', email='motor@teste.com', senha='senha1234')
    criar_barca(client)
    logout(client)

    registar_e_verificar(client, nome='Passageiro', email='pass@teste.com', senha='senha1234')
    carona_id = Carona.query.first().id

    client.post(f'/reservar/{carona_id}', follow_redirects=True)
    client.post(f'/reservar/{carona_id}', follow_redirects=True)
    assert Reserva.query.count() == 1


def test_cancelar_reserva(client):
    """Passageiro consegue cancelar a sua reserva — tabela fica vazia."""
    registar_e_verificar(client, nome='Motorista', email='motor@teste.com', senha='senha1234')
    criar_barca(client)
    logout(client)

    registar_e_verificar(client, nome='Passageiro', email='pass@teste.com', senha='senha1234')
    carona_id = Carona.query.first().id

    client.post(f'/reservar/{carona_id}', follow_redirects=True)
    reserva_id = Reserva.query.first().id

    r = client.post(f'/cancelar_reserva/{reserva_id}', follow_redirects=True)
    assert r.status_code == 200
    assert Reserva.query.count() == 0


# ── Cancelar barca ────────────────────────────────────────────────────────────

def _barca_com_passageiros(client, n=2):
    """Motorista publica uma barca e n passageiros reservam. Fica sem sessao."""
    registar_e_verificar(client, nome='Motorista', email='motor@teste.com')
    criar_barca(client)
    logout(client)
    carona_id = Carona.query.first().id
    for i in range(n):
        registar_e_verificar(client, nome=f'Passageiro {i}', email=f'pass{i}@teste.com',
                             telefone=f'91000010{i}')
        client.post(f'/reservar/{carona_id}', follow_redirects=True)
        logout(client)
    EMAILS_ENVIADOS.clear()  # so interessam os emails do cancelamento
    return carona_id


def test_dono_cancela_barca(client):
    """O dono cancela a sua barca: ela desaparece."""
    registar_e_verificar(client)
    criar_barca(client)
    carona_id = Carona.query.first().id

    r = client.post(f'/cancelar_carona/{carona_id}', follow_redirects=True)
    assert r.status_code == 200
    assert 'Barca cancelada' in r.get_data(as_text=True)
    assert db.session.get(Carona, carona_id) is None


def test_nao_dono_nao_cancela_barca(client):
    """Quem nao e o dono nao consegue cancelar: barca e reservas ficam intactas."""
    carona_id = _barca_com_passageiros(client, n=1)
    registar_e_verificar(client, nome='Intruso', email='intruso@teste.com', telefone='910000200')

    r = client.post(f'/cancelar_carona/{carona_id}', follow_redirects=True)
    assert 'Nao tens permissao' in r.get_data(as_text=True)
    assert db.session.get(Carona, carona_id) is not None
    assert Reserva.query.count() == 1
    assert not any('cancelada' in e['subject'] for e in EMAILS_ENVIADOS)


def test_cancelar_barca_apaga_reservas(client):
    """Cancelar a barca apaga tambem as reservas associadas."""
    carona_id = _barca_com_passageiros(client, n=2)
    assert Reserva.query.count() == 2
    fazer_login(client, 'motor@teste.com', 'senha1234')

    client.post(f'/cancelar_carona/{carona_id}', follow_redirects=True)
    assert Reserva.query.count() == 0


def test_cancelar_barca_avisa_passageiros(client):
    """Cada passageiro recebe um email de cancelamento; o motorista nao."""
    carona_id = _barca_com_passageiros(client, n=2)
    fazer_login(client, 'motor@teste.com', 'senha1234')

    r = client.post(f'/cancelar_carona/{carona_id}', follow_redirects=True)
    assert 'Avisámos 2 passageiro(s)' in r.get_data(as_text=True)
    destinatarios = sorted(e['to'] for e in EMAILS_ENVIADOS)
    assert destinatarios == ['pass0@teste.com', 'pass1@teste.com']
    assert all('Lagos → Cordoama' in e['html'] for e in EMAILS_ENVIADOS)


def test_nao_cancela_barca_expirada(client):
    """Uma barca ja realizada nao pode ser cancelada."""
    registar_e_verificar(client)
    criar_barca(client)
    carona = Carona.query.first()
    carona.data = (datetime.now() - timedelta(days=1)).strftime('%d/%m/%Y')
    db.session.commit()

    r = client.post(f'/cancelar_carona/{carona.id}', follow_redirects=True)
    assert 'Nao podes cancelar uma barca ja realizada' in r.get_data(as_text=True)
    assert db.session.get(Carona, carona.id) is not None


def test_cancelar_barca_por_get_da_405(client):
    """/cancelar_carona so aceita POST."""
    registar_e_verificar(client)
    criar_barca(client)
    carona_id = Carona.query.first().id
    assert client.get(f'/cancelar_carona/{carona_id}').status_code == 405
    assert db.session.get(Carona, carona_id) is not None


# ── Campos numericos ──────────────────────────────────────────────────────────

def test_criar_barca_vagas_invalidas(client):
    """Vagas que nao sao numero ou fora de 1-8 mostram aviso, sem erro 500 nem gravar."""
    registar_e_verificar(client)
    for vagas in ['abc', '', '0', '9', '2.5']:
        r = criar_barca(client, vagas=vagas)
        assert r.status_code == 200, vagas
        assert 'Numero de vagas invalido' in r.get_data(as_text=True), vagas
    assert Carona.query.count() == 0


def test_editar_barca_vagas_invalidas(client):
    """Editar com vagas invalidas mostra aviso e nao altera a barca."""
    registar_e_verificar(client)
    criar_barca(client, vagas=3)
    carona = Carona.query.first()
    for vagas in ['abc', '0', '9']:
        r = client.post(f'/editar_carona/{carona.id}', data={
            'origem': 'Sagres', 'destino': 'Arrifana', 'data': amanha(),
            'hora': '09:00', 'vagas': vagas, 'prancha': 'Qualquer',
        }, follow_redirects=True)
        assert r.status_code == 200, vagas
        assert 'Numero de vagas invalido' in r.get_data(as_text=True), vagas
    db.session.refresh(carona)
    assert carona.vagas_totais == 3
    assert carona.ponto_partida == 'Lagos'


def test_avaliar_nota_invalida(client):
    """Nota que nao e numero ou fora de 1-5 e recusada; uma nota valida e gravada."""
    registar_e_verificar(client, nome='Motorista', email='motor@teste.com', senha='senha1234')
    criar_barca(client)
    logout(client)

    registar_e_verificar(client, nome='Passageiro', email='pass@teste.com', senha='senha1234')
    carona = Carona.query.first()
    client.post(f'/reservar/{carona.id}', follow_redirects=True)
    # So se avalia depois da carona: passa-a para ontem
    carona.data = (datetime.now() - timedelta(days=1)).strftime('%d/%m/%Y')
    db.session.commit()
    motorista_id = carona.motorista_id

    for nota in ['abc', '0', '6', 'nan', 'inf']:
        r = client.post(f'/avaliar/{carona.id}', data={f'nota_{motorista_id}': nota},
                        follow_redirects=True)
        assert r.status_code == 200, nota
        assert 'Nota invalida' in r.get_data(as_text=True), nota
    assert Avaliacao.query.count() == 0

    client.post(f'/avaliar/{carona.id}', data={f'nota_{motorista_id}': '4'},
                follow_redirects=True)
    assert Avaliacao.query.count() == 1


def _imagem(fmt, tamanho, modo='RGB'):
    buf = io.BytesIO()
    Image.new(modo, tamanho).save(buf, fmt)
    buf.seek(0)
    return buf


def enviar_foto(client, conteudo, nome):
    return client.post('/editar_perfil', data={'foto': (conteudo, nome)},
                       content_type='multipart/form-data', follow_redirects=True)


def test_upload_foto_valida(client, app, tmp_path):
    """PNG valido e gravado como JPEG reduzido para no maximo 200x200."""
    app.config['UPLOAD_FOLDER'] = str(tmp_path)
    registar_e_verificar(client)
    r = enviar_foto(client, _imagem('PNG', (800, 600), 'RGBA'), 'foto.png')
    assert 'Foto actualizada' in r.data.decode('utf-8')

    usuario = Usuario.query.filter_by(email='ana@teste.com').first()
    assert usuario.foto_url == f'user_{usuario.id}.jpg'
    with Image.open(tmp_path / usuario.foto_url) as img:
        assert img.format == 'JPEG'
        assert max(img.size) <= 200


def test_upload_ficheiro_que_nao_e_imagem(client, app, tmp_path):
    """Um ficheiro .jpg que nao e imagem e recusado sem erro 500."""
    app.config['UPLOAD_FOLDER'] = str(tmp_path)
    registar_e_verificar(client)
    r = enviar_foto(client, io.BytesIO(b'isto nao e uma imagem'), 'foto.jpg')
    assert r.status_code == 200
    assert 'Imagem inválida' in r.data.decode('utf-8')
    assert Usuario.query.filter_by(email='ana@teste.com').first().foto_url == ''


def test_upload_imagem_gigante_recusada(client, app, tmp_path):
    """Imagem com dimensoes enormes (decompression bomb) e recusada."""
    app.config['UPLOAD_FOLDER'] = str(tmp_path)
    registar_e_verificar(client)
    r = enviar_foto(client, _imagem('PNG', (6000, 5000), '1'), 'bomba.png')
    assert 'Imagem inválida' in r.data.decode('utf-8')
    assert list(tmp_path.iterdir()) == []


def test_headers_de_seguranca(client):
    """Todas as respostas levam os cabecalhos de seguranca."""
    r = client.get('/')
    assert "frame-ancestors 'none'" in r.headers['Content-Security-Policy']
    assert r.headers['X-Frame-Options'] == 'DENY'
    assert r.headers['X-Content-Type-Options'] == 'nosniff'
    assert r.headers['Referrer-Policy'] == 'strict-origin-when-cross-origin'


def test_cookie_de_sessao_httponly_samesite(client):
    """O cookie de sessao e HttpOnly e SameSite=Lax."""
    registar(client)
    verificar_email_de(client, 'ana@teste.com')
    r = client.post('/login', data={'email': 'ana@teste.com', 'senha': 'senha1234'})
    cookie = r.headers['Set-Cookie']
    assert 'HttpOnly' in cookie
    assert 'SameSite=Lax' in cookie


def test_minha_conta_sem_login(client):
    """Aceder a /minha_conta sem sessao redireciona para /login."""
    r = client.get('/minha_conta', follow_redirects=False)
    assert r.status_code == 302
    assert '/login' in r.headers['Location']


# ── CSRF ──────────────────────────────────────────────────────────────────────

def _token_csrf(html):
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m, 'formulario sem campo csrf_token'
    return m.group(1)


def test_csrf_post_sem_token_recusado(client, app):
    """Com CSRF ligado, um POST sem token mostra aviso amigavel e nao grava nada."""
    registar_e_verificar(client)
    app.config['WTF_CSRF_ENABLED'] = True

    r = client.post('/nova', data={
        'origem': 'Lagos', 'destino': 'Cordoama', 'data': amanha(),
        'hora': '08:00', 'vagas': 3, 'prancha': 'Qualquer',
    }, headers={'Referer': 'http://localhost/nova'}, follow_redirects=True)
    assert r.status_code == 200
    assert 'O formulário expirou ou é inválido' in r.get_data(as_text=True)
    assert Carona.query.count() == 0


def test_csrf_post_com_token_aceite(client, app):
    """Com CSRF ligado, um POST com o token do formulario e aceite."""
    registar_e_verificar(client)
    app.config['WTF_CSRF_ENABLED'] = True

    token = _token_csrf(client.get('/nova').get_data(as_text=True))
    client.post('/nova', data={
        'csrf_token': token, 'origem': 'Lagos', 'destino': 'Cordoama',
        'data': amanha(), 'hora': '08:00', 'vagas': 3, 'prancha': 'Qualquer',
    }, follow_redirects=True)
    assert Carona.query.count() == 1


def test_csrf_redirecionamento_externo_ignorado(client, app):
    """Se o Referer for de outro site, o aviso de CSRF volta para a pagina inicial."""
    registar_e_verificar(client)
    app.config['WTF_CSRF_ENABLED'] = True

    r = client.post('/nova', data={}, headers={'Referer': 'https://malicioso.example/x'})
    assert r.status_code == 302
    assert r.headers['Location'] == '/'


def test_logout_por_get_nao_termina_sessao(client):
    """/logout so aceita POST: um GET (ex.: <img src>) da 405 e a sessao continua."""
    registar_e_verificar(client)
    r = client.get('/logout')
    assert r.status_code == 405
    assert client.get('/minha_conta').status_code == 200
