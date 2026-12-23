# Canal de notícias de tênis no Telegram

## Custos (conferidos em 23/12/2026; confirme antes de assinar)
| Item | Custo |
|---|---|
| Telegram Bot API | grátis |
| Gemini API (tradução e resumo) | nível gratuito, com cota por projeto visível no AI Studio. O Google pode usar os textos enviados para melhorar produtos (aqui só vão notícias públicas) |
| Railway Hobby (recomendado) | US$ 5/mês, inclui US$ 5 de uso; este bot é pequeno |
| healthchecks.io (alerta se o bot morrer) | plano gratuito |

Alternativa sem mensalidade: VM Always Free da Oracle Cloud (exige cartão; pode faltar capacidade;
a Oracle pode recolher VMs ociosas, e este bot é quase ocioso). Render grátis e Railway Free não
são indicados: o serviço gratuito do Render dorme sem tráfego, e worker não tem plano grátis.

## Arquitetura
RSS dos veículos + Google Notícias (só domínios confiáveis) → SQLite (fila e histórico) →
Gemini (relevância, duplicatas entre idiomas, atualização, urgência, texto em português) →
trava contra números inventados → Telegram. Um processo, um ciclo a cada 30 min, com o horário
do último ciclo gravado no banco.

## 1. Bot e canal
1. No Telegram, abra **@BotFather**, envie `/newbot`, escolha nome e usuário (terminado em `bot`).
   Guarde o token e não o mostre a ninguém (se vazar: `/revoke`).
2. Crie o canal. Em *Administradores → Adicionar administrador*, procure o usuário do bot e deixe
   ativada a permissão de **publicar mensagens**.
3. ID do canal: se for público, use `@nomedocanal`. Se for privado, publique algo no canal, abra
   `https://api.telegram.org/bot<TOKEN>/getUpdates` e copie `channel_post.chat.id` (começa com -100).
4. Seu ID para alertas: envie `/start` ao seu bot, abra o mesmo endereço e copie `message.chat.id`.

## 2. Chave do Gemini
Em aistudio.google.com, *Get API key*. Não ative faturamento se quiser ficar no nível gratuito.

## 3. Teste no computador (recomendado, uma vez; Python 3.10+)
    python -m venv .venv
    source .venv/bin/activate          # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    cp .env.example .env               # Windows: copy .env.example .env   (preencha)
    python -m unittest                 # testes automáticos
    python -m bot.main doctor          # bot, canal, Gemini, cada fonte e um link de cada
    python -m bot.main test-message    # mensagem de teste no canal
    python -m bot.main once            # um ciclo real (Linux/macOS)
No Windows, `once` e `run` não funcionam (usam trava de Linux): rode-os no servidor.
Fonte com `FALHA` no doctor: troque a URL ou remova a linha em `config/sources.yaml`.

## 4. Colocar no ar (Railway)
1. Crie um repositório **privado** no GitHub e envie os arquivos (sem o `.env`).
2. Em railway.com: *New Project → Deploy from GitHub repo*. O `Dockerfile` é detectado.
3. Assine o plano Hobby.
4. **Crie um Volume no serviço, com mount path `/data`.** Sem ele o histórico some a cada deploy
   e há risco de notícias repetidas.
5. Em *Variables*, cadastre as variáveis do `.env.example` (deixe `DATA_DIR=/data`).
6. Mantenha 1 réplica, sem domínio público e sem *Serverless/App Sleeping*; reinício: *Always*
   (ou *On failure*). Faça o deploy e veja os *Logs*: deve aparecer `coleta:` e `publicações`.
7. Em healthchecks.io crie um check (período 30 min, tolerância 45 min), ative o aviso por e-mail
   ou Telegram e cole a URL em `HEALTHCHECK_URL`.

### Alternativa: VPS ou Oracle (Ubuntu)
    sudo apt update && sudo apt install -y docker.io docker-compose-v2
    # copie a pasta para o servidor, crie o .env, e dentro dela:
    sudo docker compose up -d --build
    sudo docker compose logs -f

## 5. Testes obrigatórios no ar
| # | Teste | Como fazer |
|---|---|---|
|1| Envia ao canal | `python -m bot.main test-message` |
|2-4| Notícias reais, links, atualidade | `python -m bot.main doctor` e abra os links publicados |
|5| Ciclo de 30 min | dois `coleta:` nos logs com 30 min de diferença |
|6| Sem duplicatas | acompanhe o canal por 48 h |
|7| Reinício | *Restart* no Railway: não pode republicar |
|8| Erros de conexão | logs mostram `fonte ... falhou` sem parar o bot |
|9| Computador desligado | desligue e confira o canal depois |

## Diagnóstico
- Logs: painel do Railway ou `/data/bot.log`. Resumo: `python -m bot.main status`.
- Alertas chegam em `ADMIN_CHAT_ID` (repetição limitada a 6 h). Se o processo morrer, quem avisa
  é o healthchecks.io.
- `HTTP 429` do Gemini: a fila espera o próximo ciclo. Se persistir, veja a cota no AI Studio.
- Modelo não encontrado: altere `GEMINI_MODEL`.
- "Envio sem confirmação": confira o canal; por segurança o bot não reenvia.

## Limitações
- **Não há placar ponto a ponto.** Jogos ao vivo, ranking, calendário e sorteios aparecem quando
  um veículo publica sobre eles. Placar em tempo real exige API esportiva (em geral paga).
- Reuters, AP, ATP, WTA, ITF, Grand Slams e L'Équipe entram via Google Notícias: o link passa pelo
  Google antes de abrir a matéria, e há só o título (resumo curto). A cobertura não é garantida.
- A trava confere números, não todos os fatos. A IA pode errar nomes ou interpretar mal um título:
  revise o canal nos primeiros dias.
- "Mais de um veículo" não é checagem editorial independente (podem repetir a mesma agência).
- Respeite os termos das fontes. Os feeds costumam ser destinados a uso pessoal/não comercial:
  antes de monetizar o canal, confira os termos ou peça autorização.
- O atraso típico é de até 30 min, além do tempo do próprio veículo.
