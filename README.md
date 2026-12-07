# 🌊 OndaGo

**Plataforma de caronas para quem vive o mar.**

🔗 **App online:** [ondago.onrender.com](https://ondago.onrender.com)

> Alojado no plano gratuito do Render — se o servidor estiver a dormir, a primeira visita pode demorar uns 30 a 50 segundos a acordar.

---

## A história por trás do app

Cresci no José Walter, em Fortaleza. Surfista desde jovem, sem carro e sem praia perto. Todo fim de semana era a mesma coisa: prancha debaixo do braço, autocarro lotado, sol na cabeça. Nunca deixei de surfar por causa disso, mas a dificuldade ficou guardada.

Hoje vivo em Lagos, Portugal, onde sou instrutor de surf e estudante de Análise e Desenvolvimento de Sistemas (ADS). O problema mudou de continente, mas não desapareceu: continuo sem carro, os melhores spots ficam longe e as apps de transporte não aceitam prancha.

O OndaGo nasceu daí. Quem tem lugar no carro publica a viagem, e quem precisa de boleia reserva uma vaga. Mas a ideia nunca foi só o transporte. O que sempre me prendeu ao surf foi a comunidade: chegar sozinho a um spot e sair de lá com amigos. O OndaGo quer recuperar isso, para que no caminho para a água se conheça gente, se troquem dicas e se descubram ondas novas.

É o app que eu precisava de ter tido aos 18 anos em Fortaleza, e que continuo a precisar hoje em Lagos.

---

## Funcionalidades

- **Registo e login com verificação de email.** A conta só fica ativa depois de clicar no link enviado por email (via Resend). As passwords são guardadas com hash.
- **Mural de caronas ("barcas").** Lista as viagens disponíveis com destino, hora, vagas livres e tipo de prancha aceite. As viagens que já passaram saem do mural automaticamente.
- **Publicar barca.** Com data e hora marcadas, ou com a opção **"saída imediata"** para quem está prestes a sair.
- **Reservar e cancelar vaga.** O sistema impede reservas duplicadas, reservas na própria barca e reservas em barcas lotadas ou expiradas.
- **Editar barca.** O motorista pode alterar destino, data, hora, vagas e tipo de prancha, mas não pode reduzir as vagas para menos do que as reservas já feitas.
- **Perfil com foto.** A imagem é redimensionada automaticamente no upload com o Pillow. O perfil mostra também o nível de surf e o histórico de viagens.
- **Avaliações mútuas.** Depois da viagem, o motorista avalia os passageiros e os passageiros avaliam o motorista. O perfil mostra a média das avaliações.
- **Dark mode.** A preferência fica guardada no browser.
- **Design mobile-first.** Pensado para ser usado no telemóvel, à beira da praia.
- **Segurança.** Rate limiting nas rotas de login e registo (Flask-Limiter), segredos em variáveis de ambiente e verificação de segredos com o ggshield antes de cada commit.
- **Testes automatizados** com pytest, que cobrem registo, verificação de email, login, criação de barcas, reservas e cancelamentos.

---

## Stack

| Camada | Tecnologia |
|---|---|
| Linguagem | Python 3.12 |
| Framework web | Flask |
| Base de dados | PostgreSQL (produção) com SQLAlchemy / Flask-SQLAlchemy |
| Autenticação | Flask-Login + Werkzeug (hash de passwords) |
| Email | Resend |
| Imagens | Pillow |
| Segurança | Flask-Limiter, python-dotenv |
| Frontend | HTML e CSS com templates Jinja2 |
| Servidor | Gunicorn |
| Deploy | Render (web service + PostgreSQL gerido) |
| Testes | pytest |

---

## Como correr localmente

**Requisitos:** Python 3.12 e Git.

```bash
# 1. Clonar o repositório
git clone https://github.com/joaogtec/ondago.git
cd ondago

# 2. Criar e ativar o ambiente virtual
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # macOS / Linux

# 3. Instalar as dependências
pip install -r requirements.txt
```

O `requirements.txt` inclui todas as dependências do projeto:

```
Flask · Flask-Login · Flask-Limiter · Flask-SQLAlchemy · SQLAlchemy · Werkzeug
python-dotenv · pillow · resend · gunicorn · psycopg2-binary
```

**4. Criar um ficheiro `.env`** na raiz do projeto:

```env
SECRET_KEY=uma_chave_aleatoria_e_longa
RESEND_API_KEY=a_tua_chave_do_resend
# Opcional: sem DATABASE_URL, o app usa um ficheiro SQLite local (só para desenvolvimento)
DATABASE_URL=postgresql://utilizador:password@localhost:5432/ondago
```

Para gerar uma `SECRET_KEY`: `python -c "import secrets; print(secrets.token_hex(32))"`

**5. Iniciar o app**

```bash
python app.py
```

Abre [http://127.0.0.1:5000](http://127.0.0.1:5000) no browser. As tabelas são criadas automaticamente no primeiro arranque.

### Correr os testes

```bash
pip install pytest
pytest test_ondago.py
```

Os testes usam uma base de dados SQLite em memória, isolada em cada teste, por isso não mexem nos teus dados.

---

## Estrutura do projeto

```
ondago/
├── app.py              # Rotas, autenticação, email, uploads
├── models.py           # Modelos: Usuario, Carona, Reserva, Avaliacao
├── test_ondago.py      # Testes automatizados (pytest)
├── requirements.txt
├── render.yaml         # Infraestrutura do Render (web service + PostgreSQL)
├── static/uploads/     # Fotos de perfil
└── templates/
    ├── base.html       # Layout comum + dark mode
    ├── index.html      # Mural de caronas
    ├── nova_carona.html
    ├── editar_carona.html
    ├── reservar.html
    ├── avaliar.html
    ├── minha_conta.html
    ├── login.html
    ├── registro.html
    └── verificar_email.html
```

---

## Próximos passos

- [ ] Recuperação de password por email
- [ ] Proteção CSRF em todos os formulários (Flask-WTF)
- [ ] Migrações da base de dados com Flask-Migrate
- [ ] Armazenamento das fotos de perfil na cloud (ex.: Cloudinary ou S3)
- [ ] Motorista poder cancelar uma barca e avisar os passageiros
- [ ] Notificações por WhatsApp quando uma vaga é reservada
- [ ] Domínio próprio e envio de email com remetente verificado
- [ ] Comunidade: spots favoritos, conquistas e perfis mais completos
- [ ] Alargar a outros desportos de natureza (bodyboard, kitesurf, escalada)

---

## Sobre mim

Sou o **João Gabriel**: instrutor de surf, estudante de ADS e a pessoa que precisava deste app. O OndaGo começou como projeto paralelo à faculdade e tornou-se a forma como aprendo desenvolvimento web de ponta a ponta, desde a modelação da base de dados até ao deploy em produção.

Se quiseres trocar ideias sobre o projeto, ou sobre ondas, estou disponível pelo [GitHub](https://github.com/joaogtec).
