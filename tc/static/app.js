// Social Agentes: o mínimo de JavaScript pra cara de app. Tudo funciona sem ele, só com menos conforto.
document.documentElement.classList.add('js');

// Tela de espera enquanto os agentes trabalham, com as etapas em sequência
const espera = document.getElementById('carregando');
const esperaMsg = document.getElementById('carregando-msg');
document.querySelectorAll('form[data-carregando]').forEach(f => f.addEventListener('submit', e => {
  const valor = e.submitter && e.submitter.value;
  if (valor === 'ajustar' && f.feedback && !f.feedback.value.trim()) {
    e.preventDefault(); abrirAjuste(f); return;
  }
  const msgs = (valor === 'aprovar' ? 'Salvando a aprovação…' : f.dataset.carregando).split('|');
  let i = 0; esperaMsg.textContent = msgs[0]; espera.hidden = false;
  setInterval(() => { i = Math.min(i + 1, msgs.length - 1); esperaMsg.textContent = msgs[i]; }, 6000);
  setTimeout(() => f.querySelectorAll('button').forEach(b => b.disabled = true), 0);
}));

// Pedir ajuste: abre o campo de texto na barra de aprovação
function abrirAjuste(f) {
  const painel = f.querySelector('.painel-ajuste');
  if (painel) { painel.hidden = false; painel.querySelector('textarea').focus(); }
}
document.querySelectorAll('[data-abrir-ajuste]').forEach(b => b.addEventListener('click', () => abrirAjuste(b.closest('form'))));

// Sugestões de assunto: um clique põe o termo no campo
document.querySelectorAll('.chip-sugestao').forEach(b => b.addEventListener('click', () => {
  const campo = document.getElementById(b.dataset.campo);
  const atuais = campo.value.split(',').map(t => t.trim()).filter(Boolean);
  if (!atuais.includes(b.dataset.termo)) atuais.push(b.dataset.termo);
  campo.value = atuais.join(', '); campo.focus();
}));

// Abas das semanas do plano
const abas = document.querySelectorAll('.aba[data-semana]');
abas.forEach(a => a.addEventListener('click', () => {
  abas.forEach(x => x.classList.toggle('ativa', x === a));
  document.querySelectorAll('.semana').forEach(s => s.classList.toggle('ativa', s.dataset.semana === a.dataset.semana));
}));

// Cadastro guiado do Meu negócio: um passo por vez, com o indicador clicável. Salvar fica sempre à mão.
const cadastro = document.querySelector('form.cadastro');
if (cadastro) {
  const passos = [...cadastro.querySelectorAll('.passo')];
  const botoes = [...cadastro.querySelectorAll('.passo-botao')];
  const ant = cadastro.querySelector('[data-passo-anterior]');
  const prox = cadastro.querySelector('[data-passo-proximo]');
  const salvar = cadastro.querySelector('[data-salvar]');
  let atual = Math.max(0, passos.findIndex(p => p.classList.contains('ativo')));
  const mostrar = i => {
    atual = Math.min(Math.max(i, 0), passos.length - 1);
    passos.forEach((p, j) => p.classList.toggle('ativo', j === atual));
    botoes.forEach((b, j) => { b.classList.toggle('ativo', j === atual); b.classList.toggle('feito', j < atual); });
    ant.hidden = atual === 0; prox.hidden = atual === passos.length - 1;
    salvar.classList.toggle('principal', prox.hidden);
  };
  botoes.forEach((b, j) => b.addEventListener('click', () => mostrar(j)));
  ant.addEventListener('click', () => mostrar(atual - 1));
  prox.addEventListener('click', () => { mostrar(atual + 1); cadastro.scrollIntoView({ block: 'start' }); });
  cadastro.addEventListener('invalid', e => mostrar(passos.indexOf(e.target.closest('.passo'))), true);
  mostrar(atual);
}

// Produção: vistas da semana (Posts, Grade do perfil, Calendário)
document.querySelectorAll('.vista[data-vista]').forEach(b => b.addEventListener('click', () => {
  const semana = b.closest('.semana') || document;
  semana.querySelectorAll('.vista').forEach(x => x.classList.toggle('ativa', x === b));
  semana.querySelectorAll('.painel-vista').forEach(p => p.classList.toggle('ativa', p.dataset.painel === b.dataset.vista));
}));

// Carrossel da prévia: contador e pontos acompanham a lâmina visível
document.querySelectorAll('.carrossel-trilho').forEach(t => {
  const celular = t.closest('.celular');
  const contador = celular.querySelector('.carrossel-contador');
  const pontos = [...celular.querySelectorAll('.carrossel-pontos i')];
  const total = t.children.length;
  const marcar = () => {
    const i = Math.round(t.scrollLeft / Math.max(1, t.clientWidth));
    if (contador) contador.textContent = (i + 1) + '/' + total;
    pontos.forEach((p, j) => p.classList.toggle('ativo', j === i));
  };
  t.addEventListener('scroll', marcar, { passive: true }); marcar();
});

// Enquanto os agentes trabalham, a página se atualiza sozinha (menos quando o dono está escrevendo)
const intervalo = Number(document.body.dataset.atualizar || 0);
if (intervalo) setTimeout(function recarregar() {
  const escrevendo = [...document.querySelectorAll('textarea,input[type=text]')].some(c => c.value.trim() || c === document.activeElement);
  if (escrevendo) setTimeout(recarregar, intervalo * 1000); else location.reload();
}, intervalo * 1000);
