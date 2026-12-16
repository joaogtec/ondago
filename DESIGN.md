# OndaGo — Guia de Design

> Referência visual para aplicar ao app. Põe este ficheiro no repositório (ex.: `DESIGN.md`) e o Claude Code segue-o em cada página.
> Objetivo: tirar o ar "de template" (creme + serifa + terracota) e dar ao OndaGo uma identidade de app de boleias de surf — limpa, de confiança, com alma de oceano. Baseado na maqueta aprovada.

---

## Princípios
- Base limpa (branco-frio) + **uma** cor forte: o **azul-oceano** (teal).
- **Vermelho só para perigo** (apagar conta). **Âmbar só para "a sair agora".**
- Em cada cartão de barca, a **rota é a estrela**. Sinais de confiança sempre visíveis (★ avaliação, nº de boleias).
- Mobile-first, alvos de toque grandes.
- **Proibido:** fundo creme/bege, tipografia serifada, acento terracota, etiquetas em MAIÚSCULAS espaçadas.

## Tokens (colar no CSS global)
```css
:root{
  --bg:#f6fafa; --surface:#ffffff; --ink:#0c2930; --muted:#5f7c84; --line:#e4edee;
  --accent:#0e7c8b; --accent-deep:#0a5a66; --accent-soft:#d8ecef; --chip-bg:#eef4f5;
  --sun:#ef9d35; --sun-soft:#fcecd4; --danger:#d5473e;
  --radius-card:20px; --radius-btn:13px; --radius-pill:999px;
}
body{
  background:var(--bg); color:var(--ink);
  font-family:'Plus Jakarta Sans',system-ui,-apple-system,sans-serif;
}
```

**Fonte: Plus Jakarta Sans** (Google Fonts), pesos 400/500/600/700/800. Ligar no `<head>`:
```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet">
```
Números (horas, datas, vagas): `font-variant-numeric: tabular-nums;`

## Escala de tipos
- Marca / título da app: **21px, peso 800**
- Título de secção (ex.: "Barcas disponíveis"): **18px, 800**
- Rota do cartão: **~18px, 800**
- Texto normal: **14–15px, 500**
- Meta / secundário: **13px, 600**, cor `--muted`
- Chip / pequeno: **12px, 600**

## Componentes
- **Botão primário:** fundo `--accent`, texto branco, peso 700, radius `--radius-btn`, padding 11px 18px.
- **Botão indisponível / fantasma** (ex.: barca cheia): fundo `--accent-soft`, texto `--accent-deep`.
- **Cartão de barca:** fundo branco, borda 1px `--line`, radius `--radius-card`, sombra subtil. Estrutura: rota grande no topo → linha meta (hora · prancha) → rodapé com motorista (avatar + nome + ★ avaliação) e botão **Reservar**.
- **Chip:** fundo `--chip-bg`, texto `--muted`, pill.
- **Selo "A sair agora":** fundo `--sun-soft`, texto âmbar, pill, com um ponto `--sun`. Só nas barcas de saída imediata.
- **Barra inferior (tabs):** fundo branco, borda de topo `--line`, item ativo em `--accent`. Tabs: Mural · Publicar (+) · Conta.
- **Zona de Perigo** (só nas Definições): título e botão em `--danger`.

## Mudanças funcionais a implementar
1. **Margem de 30 min na "saída imediata":** uma barca "a sair agora" deve continuar no mural até **30 min depois** da hora de partida (hoje desaparece logo). Mudança na lógica de "expirada" e na query do mural.
2. **Página de Definições:** juntar numa só página — Editar perfil, Trocar password, Notificações, e no fim uma **Zona de Perigo** com **Apagar conta**. Ao fazê-lo, **arranjar o `/apagar_conta`** (está partido — tem de apagar em cascata as barcas e reservas do utilizador; RGPD / item B1).

## Plano de implementação (página a página, plano primeiro)
1. **Tokens + fonte globais** (base.html / CSS partilhado) — a fundação.
2. **Mural** (home) — cartões, CTA "Oferecer boleia", barra de tabs.
3. **Publicar barca · Reservar · Perfil** — aplicar os mesmos componentes.
4. **Página de Definições** + arranjar o apagar conta.
5. **Lógica da margem de 30 min.**

Em cada passo, o Claude Code **mostra o plano antes de alterar** — revemos juntos, só depois aplica.
