# Secretaria Geral — módulos Ocorrências, Membros e Aniversariantes (Flask + PostgreSQL 16)

## 1. Pré-requisitos (Windows)
- **Python 3.11+** (python.org, marcar "Add python.exe to PATH").
- **PostgreSQL 16** (postgresql.org/download/windows). Guarde a senha do usuário `postgres`. O instalador já inclui as extensões `unaccent` e `pg_trgm`.

## 2. Criar os bancos (uma vez)
PowerShell ou Git Bash (se `psql` não for reconhecido, use o "SQL Shell (psql)" do menu Iniciar):

    psql -U postgres -c "CREATE DATABASE secretaria"
    psql -U postgres -c "CREATE DATABASE secretaria_test"

As extensões são criadas pela própria migration (usuário `postgres` tem permissão). Para criar manualmente:
`psql -U postgres -d secretaria -c "CREATE EXTENSION IF NOT EXISTS unaccent; CREATE EXTENSION IF NOT EXISTS pg_trgm;"`

## 3. Instalar
Dê dois cliques em **instalar.bat** (cria `.venv`, instala dependências e cria o `.env` a partir do `.env.example`, sem sobrescrever um `.env` existente).

## 4. Configurar o .env
Edite `DATABASE_URL` (com a senha do postgres), `SECRET_KEY` (texto longo e aleatório), `ADMIN_PASSWORD` (mín. 8 caracteres) e `TEST_DATABASE_URL`.
Se a senha tiver `@ # / :` troque por `%40 %23 %2F %3A` na URL.

## 5. Migrations e administrador
    # PowerShell                          # Git Bash
    .\.venv\Scripts\Activate.ps1          source .venv/Scripts/activate
    python app.py migrate

Cria as tabelas pendentes e o usuário `admin` (senha = `ADMIN_PASSWORD`) **somente se ele não existir**; a senha nunca é redefinida depois. As migrations **não** rodam ao iniciar o app. Para conferir: `python app.py check`.

### Trocar a senha do admin depois
    python app.py senha
(pede a nova senha duas vezes). Mudar `ADMIN_PASSWORD` no `.env` depois do primeiro `migrate` **não** altera a senha já criada.

## 6. Iniciar
Dê dois cliques em **iniciar.bat** (ou `python app.py`) e abra http://localhost:5000. Login: `admin` + a senha do `ADMIN_PASSWORD`. O iniciar.bat reinicia normalmente após religar o computador (o serviço do PostgreSQL sobe sozinho).

## 7. Testes
    python test_ocorrencias.py
Usa **somente** `TEST_DATABASE_URL` (o nome do banco precisa terminar em `_test`; ele é apagado e recriado a cada execução). Recusa rodar se não for assim.

## 8. Erros comuns
- `Configuração ausente: ...` → falta variável no `.env`.
- `connection refused` → serviço PostgreSQL parado (`services.msc` → postgresql-x64-16 → Iniciar).
- `password authentication failed` → senha/usuário errados na `DATABASE_URL`.
- `database "secretaria" does not exist` → passo 2.
- `Migrations pendentes` → `python app.py migrate`.
- `Extensões ausentes` → reinstale o PostgreSQL com o pacote padrão ou instale o contrib.

## 9. Preparado para publicação futura (nada foi publicado)
- **GitHub:** `.gitignore` já exclui `.env`, `.venv`, dumps e logs.
- **Render:** `gunicorn app:app`, lê `PORT`, `HOST=0.0.0.0`, `COOKIE_SECURE=1`, debug desligado, rota `/health`. Migrations por comando controlado (`python app.py migrate`), nunca no start.
- **Neon:** o banco principal é `secretaria_demo` (o antigo `neondb` não é mais usado). `DATABASE_URL` pooled (com `sslmode=require`) para o app; `DATABASE_URL_DIRECT` (conexão direta, também em `secretaria_demo`) usada só pelo `migrate`. Confira as variáveis no painel do Render: o `.env` não vai para o deploy.

## 10. Backup
    pg_dump -U postgres -Fc secretaria > backup.dump
    pg_restore -U postgres -d secretaria --clean backup.dump

## 11. Membros, Histórico e Aniversariantes
**Atualizando uma instalação existente:** copie os arquivos novos e rode `python app.py migrate` (aplica só a `002_membros.sql`, que apenas **cria** as tabelas `membros` e `historico_membro`; nada existente é alterado). Depois reinicie o app.

- **Membros** (menu): filtros por Status, Congregação, Nome, Status da Membresia e Cargo; ações Visualizar, Editar e Excluir (com confirmação). A ficha é um formulário em seções; o CEP usa o mesmo preenchimento automático da aba Ocorrências.
- **Excluir** é lógico: o cadastro some das telas, mas o registro e o histórico continuam no banco. O CPF de um membro excluído pode ser reutilizado.
- **Histórico do Membro** é permanente e só cresce: o secretário é sempre o usuário logado (gravado no servidor) e o banco bloqueia UPDATE/DELETE nessa tabela. Mudar status, congregação ou cargo nunca mexe no histórico.
- **Cargo Eclesiástico** só vale para Status da Membresia = Membro (para Congregado o sistema descarta o cargo).
- **Aniversariantes** (menu): filtros por período, mês, nome e congregação (considera dia/mês, ignora o ano; períodos que viram o ano, como 20/12 a 10/01, funcionam). **Imprimir** abre uma página limpa com os mesmos filtros. Membros com Status *Faleceu* ou *Desligado* não aparecem na lista (regra ajustável em `SEM_ANIVERSARIO`, no `app.py`).
- Testes: `python test_membros.py` (mesmo banco `*_test` dos outros testes).
- Dados de exemplo: `python gerar_membros_exemplo.py` cria ~100 membros fictícios (com histórico e aniversários espalhados pelo ano; aceita um número, ex.: `... 60`). `python gerar_membros_exemplo.py --limpar` remove só eles, identificados pelo e-mail `@exemplo.teste`.

## 12. Interface (reformulação visual)
- **CSS:** `static/css/app.css` (tokens em variáveis `:root`, componentes e regras responsivas). Serve o app e a tela de login; a impressão de aniversariantes tem CSS próprio dentro do template.
- **Telas:** `templates/index.html` (menu, telas e JavaScript), `templates/login.html` e `templates/aniversariantes_imprimir.html`. Os ícones são SVG embutidos (sem biblioteca externa).
- **Responsivo:** menu lateral fixo no desktop e recolhível (botão ☰) até 900 px; tabelas viram cartões até 1100 px; modais ocupam a tela toda no celular; filtros recolhíveis no celular.
- **Fonte:** Inter é carregada do Google Fonts; sem internet o sistema usa Segoe UI/fonte do aparelho automaticamente. O preenchimento de CEP continua usando o ViaCEP.
- Nenhuma rota, API, regra de negócio ou tabela foi alterada nesta etapa; só a marcação HTML da tela de login (agora em `login.html`).

## 13. Configuração > Faixa etária e resumo dos membros
**Ao atualizar:** copie os arquivos e rode `python app.py migrate` (aplica `003_faixas_etarias.sql`, que só cria a tabela `faixas_etarias` com os padrões). Depois reinicie o app.
- Menu **Configuração > Faixa etária**: você define até que idade vai cada faixa (padrão: Crianças até 11, Adolescentes até 17, Jovens até 29, Adultos até 59; **Idosos** começa onde Adultos termina). Os limites precisam ser crescentes. A idade é calculada em anos completos pela data de nascimento.
- A tela **Início** mostra o **Resumo dos membros**: total de ativos, membros e congregados (pela *Status da Membresia*), mulheres, homens e as 5 faixas etárias. **Só entram cadastros com Status Ativo** e não excluídos; cadastros sem data de nascimento ou sem sexo são avisados na nota do resumo (não entram nessas contagens).
- API: `GET/PUT /api/config/faixas-etarias` e `GET /api/painel/membros` (o contrato de `/api/painel` não mudou).

## 14. Etapa de "conferência" removida
Toda ocorrência registrada já vale; não existe mais "aguardando conferência". Foram removidos: o cartão do Início, o endpoint `POST /api/lotes/<id>/conferir`, o contador `conf` de `/api/painel` e a regra que só permitia editar lotes "Lançada" (agora só lotes **Cancelados** não são editáveis).
**Ao atualizar:** rode `python app.py migrate` (aplica `004_remove_conferencia.sql`): lotes que estavam "Conferida" passam a "Lançada" e o banco deixa de aceitar o valor *Conferida*. Nenhuma ocorrência é apagada; o histórico antigo ("lote conferida") é mantido.

## 15. Relatórios > Comparativo (período atual x anterior) e datas de chegada/saída
**Ao atualizar:** rode `python app.py migrate` (aplica `005_membros_chegada_saida.sql`: só **acrescenta** as colunas `data_chegada`, `data_saida` e `forma_saida` em `membros`) e reinicie.
- **Tela Relatórios:** filtros *Descrição* (Todas as ocorrências, cada tipo de ocorrência, Membros ativos, Congregados ativos e cada cargo eclesiástico), *Data inicial* e *Data final*. Mostra cartões (anterior, atual e variação), gráfico de barras por congregação e o grid **Congregação | Período anterior | Período atual** (com ▲ cresceu, ▼ diminuiu ou = manteve), linha de total e botão Imprimir.
- **Período anterior** é calculado para trás: meses fechados (um mês, trimestre, ano...) voltam o mesmo número de meses; outros períodos voltam o mesmo número de dias, terminando na véspera da data inicial.
- **Ocorrências:** contam os registros (pessoas) pela data da ocorrência dentro de cada período; canceladas não entram.
- **Membros, congregados e cargos:** é a **posição no fim de cada período**, calculada pelas datas da ficha: *Data de chegada à igreja* (veio para a igreja), *Data de recebimento* (registrado como membro) e *Data de saída* (carta de mudança, falecimento ou desligamento; só aparece com Status Desligado ou Faleceu). Quem chegou como congregado e depois foi registrado como membro conta como congregado até o recebimento e como membro depois. Na data de saída a pessoa deixa de contar.
- **Limites conhecidos** (avisados na própria tela): sem data = considerado presente em todos os períodos; Desligado/Faleceu sem data de saída não entram; congregação e cargo são os **atuais** do cadastro (não há histórico de mudanças).
- Cadastros antigos continuam válidos: as novas datas são opcionais. API: `GET /api/relatorios/comparativo` e página de impressão `/relatorios/comparativo/imprimir`.

## 16. Usuários e permissões

Dois perfis de acesso:

- **Administrador:** acesso total a todas as funções e congregações. É o único que cadastra usuários (comuns ou administradores), define o perfil, escolhe as congregações de cada um, ativa/desativa contas, redefine senhas e gerencia congregações e a configuração de faixa etária. Menu **Usuários**.
- **Usuário comum:** só enxerga e lança dados nas congregações liberadas pelo administrador. Ocorrências, membros, aniversariantes, resumo do Início, relatórios e impressões mostram somente essas congregações. Não vê (e o servidor bloqueia) Usuários, Congregações e Configuração.

Como funciona a segurança:

- Tudo é verificado **no servidor**, a cada requisição, direto no banco. Acessar uma rota ou API administrativa na mão, sem passar pela tela, retorna **403**. Registro de congregação não liberada retorna **404** (como se não existisse) e tentar gravar nela retorna erro de acesso.
- Desativar o usuário, trocar o perfil, as congregações ou a senha vale **imediatamente**, mesmo com a pessoa logada.
- O administrador não consegue rebaixar nem desativar a si mesmo, então o sistema nunca fica sem administrador. O login não pode ser alterado depois de criado. Usuários não são apagados, só desativados (o histórico dos lançamentos é preservado).
- Usuário comum precisa ter ao menos uma congregação. Membros sem congregação só aparecem para administradores.
- A migration `006_usuarios_permissoes.sql` converte perfis antigos (ex.: `secretario`) em usuário comum **sem congregação liberada**: depois de atualizar, entre como administrador e libere as congregações de cada um.
- Teste automático: `python test_usuarios.py` (usa o banco `_test`).
- **Produção (Render/Neon):** o deploy **não** roda migrations sozinho. Depois de publicar uma versão nova, rode `python app.py migrate` apontando para o banco `secretaria_demo` do Neon (use `DATABASE_URL_DIRECT` com a conexão direta; confira com `python app.py check`, que lista migrations pendentes). Sem isso, telas novas dão "Erro interno" ou "banco desatualizado".

## 15. Portal do Membro (atualização cadastral pelo próprio membro)

- **Quem libera:** somente o **Administrador**. O cartão *Acesso ao Portal do Membro* **foi removido da tela de cadastro/edição de membros**; o Portal é gerenciado em **Fichas do Portal → Portal do Membro**. As rotas do servidor continuam protegidas (403 para usuário comum).
- **Credenciais:** login (ex.: `maria.souza482`) e senha inicial aleatória de 12 caracteres são mostrados **uma única vez**, com botão *Copiar credenciais*. No banco fica só o hash.
- **Primeiro acesso:** o membro entra em `/login`, cai em `/portal` e é obrigado a criar a própria senha antes de ver o formulário.
- **O que o membro faz:** vê e altera apenas o próprio cadastro (Dados pessoais, Endereço e Dados eclesiásticos: datas de conversão e batismo). Status da membresia, cargo, congregação e datas oficiais são somente leitura. Ajuste a lista em `PORTAL_EDITAVEIS` (app.py) se quiser liberar outros campos.
- **Registro:** cada envio com mudança grava um registro permanente (antes/depois, CPF mascarado) e uma linha no Histórico do membro ("... (membro, via portal)"). Liberações, novas senhas, trocas e revogações ficam em `membro_acesso_log` (permanente).
- **Revogar:** bloqueia novos logins e derruba as sessões abertas; cadastro, conta e histórico são mantidos. Liberar de novo gera novas credenciais (mesmo login).
- **Segurança:** conta de membro só alcança as rotas do portal (lista fechada no `auth()`); o vínculo conta→cadastro vem do banco, nunca do navegador; CSRF em todas as gravações; 5 senhas erradas = 15 min de bloqueio (só contas de membro).
- **Instalação:** `python app.py migrate` (aplica `013_portal_membro.sql`; só adiciona colunas/tabelas) e reinicie. Testes: `TEST_DATABASE_URL=... python test_portal_membro.py`.

## 16. Portal do Membro com chave geral e senha única (Configuração > Portal do Membro)
- **Onde:** menu **Fichas do Portal → aba Portal do Membro** (antes ficava em Configuração; Configuração mantém só *Faixa etária* e *Fonte*). Somente **Administrador**; o servidor responde 403 para qualquer outro usuário.
- **Chave geral:** o administrador **ativa/desativa** o portal. O portal nasce **desativado**. Ativado, a tela mostra **“Portal ativado”** e uma **senha aleatória de 8 dígitos**, a mesma para todos os membros enquanto estiver ativa. Há botões para copiar a mensagem pronta (endereço + senha), copiar a senha, copiar o endereço e **gerar nova senha**.
- **Desativado:** quem abrir o endereço `/membro` vê **“O acesso está temporariamente indisponível, fale com o secretário!”**. A senha é apagada e as sessões abertas caem na próxima ação do membro. Ativar de novo gera uma senha nova.
- **Ativado:** o membro abre `/membro` e digita a **senha do portal**. Depois escolhe: **(a) “Quero fazer o meu cadastro”** (formulário em branco; ao enviar, cria o próprio cadastro) ou **(b) informa só o CPF** e toca em **“Atualizar meu cadastro”** para alterar o que já existe. Em ambos ele vê somente as 3 primeiras seções (**Dados Pessoais, Endereço e Dados Eclesiásticos**); nenhuma outra tela ou rota do sistema funciona para ele (lista fechada no `auth()`).
- **Cadastro novo feito pelo membro:** nasce com status **Ativo**, membresia **Congregado**, **sem congregação e sem cargo**; o Histórico registra “Cadastro criado pelo próprio membro no Portal do Membro”. A secretaria confere e completa a situação oficial. Limite de 30 cadastros novos por hora. CPF já existente é recusado (o membro é orientado a usar “Atualizar”).
- **Quem não tem CPF** não consegue atualizar pelo portal (a secretaria atualiza). Trata-se de um limite da identificação por CPF.
- **Nova senha ou desativação:** derrubam na hora as sessões abertas (a cada requisição o servidor compara a “versão” da senha gravada no banco).
- **Tentativa e erro:** 20 tentativas erradas em 15 minutos travam a entrada de todos por alguns minutos (tabela `portal_falhas`, sem dado pessoal).
- **Registro:** cada envio com mudança grava um registro permanente (antes/depois, CPF mascarado) e uma linha no Histórico do membro (“… (membro, via portal)”). Quem ativou, desativou ou trocou a senha fica em `portal_config_log` (permanente; a senha não é gravada ali).
- **Contas individuais (seção 15):** continuam existindo, mas também obedecem à chave geral: com o portal desativado elas veem a mesma mensagem.
- **Atenção:** a senha única fica gravada em texto no banco (o administrador precisa vê-la); trate o banco como já deve tratar. Quem sabe a senha e o CPF de um membro consegue abrir o cadastro dele; por isso toda alteração é registrada. Troque a senha quando quiser (por exemplo, a cada campanha de atualização).
- **Instalação:** `python app.py migrate` (aplica `014_portal_chave_geral.sql`; só adiciona tabelas e permite “sem usuário” nos registros de alteração) e reinicie. Testes: `TEST_DATABASE_URL=... python test_portal_codigo.py`.

## Segurança de acesso (etapas 3 a 5 da adequação LGPD)

- **Bloqueio permanente:** 5 senhas incorretas seguidas bloqueiam a conta (qualquer perfil). Não há desbloqueio por tempo nem por troca de senha.
  Só um administrador libera, em *Usuários* → **DESBLOQUEAR ACESSO** (conferido no servidor; ninguém desbloqueia a própria conta).
- **Única conta administradora bloqueada:** no servidor, `python app.py desbloquear <login>` (pede confirmação e motivo; fica na auditoria).
- **Inatividade:** 15 minutos sem uso bloqueiam a sessão; só a senha reabre (errar 5 vezes ali também bloqueia a conta).
- **Senhas:** 8 a 128 caracteres, com letras e números, diferentes do login.
- **Auditoria:** tabela `auditoria` (imutável no banco) e tela *Auditoria* para administradores. Nunca guarda senhas, hashes ou tokens.
- **Preservação:** o banco impede DELETE em membros, ocorrências, lotes, histórico, congregações, usuários e acessos; a foto do membro
  é a única exceção: há UMA foto atual por membro e a anterior é descartada de vez (ver seção 19). Exclusões no sistema são lógicas (arquivar/inativar).
- **Limite por origem (IP):** 20 falhas em 15 min recusam novas tentativas daquele IP sem contá-las contra as contas.
  No Render defina `TRUST_PROXY=1` (e `COOKIE_SECURE=1`, que também liga o HSTS).
- Migrations novas: `016_bloqueio_permanente`, `017_auditoria`, `018_preservacao_documental`. Testes novos: `python test_seguranca.py`.
- Os scripts `gerar_*_exemplo.py --limpar` que apagam registros deixam de funcionar de propósito; para limpar dados de exemplo, recrie o banco de teste.

## Portal do Membro com aprovação (etapa 6)

- O que o membro envia (atualização ou novo cadastro) vira uma **ficha pendente** (`portal_fichas`, migration 019), separada do cadastro oficial.
- Em **Fichas do Portal** (somente administrador) a Secretaria vê antes/depois e **conclui a conferência** (aí os dados são aplicados ao cadastro e a versão anterior fica guardada)
  ou **recusa** (justificativa obrigatória). O membro acompanha a situação e o motivo no próprio portal.
- Fichas aprovadas, recusadas e substituídas nunca são apagadas nem alteradas (o banco impede). Única exceção: a **imagem da foto** enviada na ficha, que o banco apaga quando a ficha é decidida (seção 19); o texto, a decisão e a justificativa ficam.
- Um novo envio do mesmo membro substitui a ficha pendente anterior (que continua guardada).
- **Verificar cadastro** abre a ficha no próprio **formulário de membro**: os campos alterados pelo membro aparecem destacados e a Secretaria completa o que só ela informa
  (situação da membresia, cargo, como o membro chegou à igreja, histórico, observações). Depois escolhe **Concluir conferência e efetivar cadastro** ou **Recusar ficha** (justificativa obrigatória). Não existe aprovação direta: o servidor só aceita o formulário completo.
  O histórico fica com dois registros: o do envio pelo membro (via portal) e o que a Secretaria acrescentou ao conferir.
- No portal, quem escolhe “quero fazer meu cadastro” vê o botão **Enviar meus dados** e a confirmação sem promessa de acompanhamento; quem entra com o CPF continua vendo **Enviar atualização** e o acompanhamento.

## LGPD: direitos dos titulares, retenção e incidentes (etapa 7)

Tela **LGPD** (somente administrador), migrations `020_portal_falhas_origem` e `021_lgpd`:
- **Finalidades e bases legais:** o sistema lista o que trata e por quê, mas as bases legais nascem como **proposta a avaliar**. A instituição escolhe e justifica cada uma
  (o consentimento não é presumido) e valida, com assessoria jurídica/encarregado. As hipóteses listadas são candidatas, não parecer jurídico.
- **Direitos do art. 18:** cada solicitação tem protocolo (SOL-AAAA-NNNNN), prazo de referência de 15 dias (art. 19, II), responsável, andamentos imutáveis e decisão fundamentada.
  A cópia dos dados do titular (JSON) só sai após conferir a identidade e fica na auditoria. **Nada é eliminado automaticamente**: anonimização/eliminação, quando cabíveis,
  são executadas por procedimento técnico autorizado e descritas na decisão.
- **Conservação:** categorias de dados com prazo **“a definir”** (nenhum prazo foi inventado). Marcadores por cadastro: arquivado, em revisão e **bloqueio administrativo**
  (o membro não altera o cadastro pelo portal enquanto estiver bloqueado). Cadastros excluídos (exclusão lógica) podem ser **restaurados** com registro.
- **Incidentes:** registro com protocolo (INC-AAAA-NNNNN), data de ciência, prazo de comunicação de 3 dias úteis (Res. CD/ANPD 15/2024; o cálculo ignora feriados e dobra para agente de
  pequeno porte, decisão da instituição), avaliação de risco e decisão documentada de comunicar ou não a ANPD e os titulares. Todo incidente permanece registrado (mínimo de 5 anos).
- **Portal do Membro:** 5 tentativas erradas por origem (IP) em 15 minutos; o secretário acompanha os alertas na tela **Auditoria**.

## Backup, integridade e testes gerais (etapas 8 e 9)

- **Backup:** `python app.py backup` (ou `backup_banco.bat`), `verificar-backup`, `testar-restauracao`, `verificar-integridade`. Procedimento completo em `docs/BACKUP_E_RESTAURACAO.md`;
  acesso restrito do aplicativo ao banco em `docs/ROLE_APLICACAO.sql`. Registro das operações: tela LGPD → Backup (migration 022).
- **Senhas:** Argon2id (instale `argon2-cffi`: `pip install -r requirements.txt`); hashes antigos são atualizados no próximo login.
- **Testes:** `python rodar_testes.py` executa todos os arquivos `test_*.py` (use um banco de teste `..._test`). Mapa pedido x implementação x teste: `docs/CONFORMIDADE_LGPD.md`.

## 17. Número de identificação da igreja (Fase 1 do módulo Carteirinhas)
Número oficial do membro nas fichas físicas e históricas. **Não é o id interno do banco.** Aparece no cadastro de membro, aba *Dados eclesiásticos*, bloco *Identificação da igreja*.
- **Texto, não número:** padrão de **4 dígitos** (`0001`, `0120`, `1000`). Número só com dígitos e menor que 4 posições é completado com zeros à esquerda (`121` → `0121`); aceita padrões antigos (`A-12/B`) exatamente como digitados. Formato: 1 a 20 caracteres (letras, dígitos, `.`, `/`, `-`), sem espaços; `0000` é recusado. Duplicidade: mesmo texto (sem diferenciar maiúsculas) **ou** mesmo valor numérico (`121` antigo = `0121`).
- **Único em toda a igreja** (todas as congregações). O índice vale também para cadastros excluídos logicamente: número histórico nunca é reaproveitado.
- **Só o Administrador atribui ou edita** (o servidor decide; tentativa de outro perfil dá 403 e fica na auditoria como *negado*). Usuário comum continua editando os demais dados e o número é preservado.
- **Obrigatório em todo cadastro NOVO**, inclusive administrativo, e na aprovação definitiva de ficha nova do Portal (a ficha chega sem número; a secretaria preenche na conferência). Como só o Administrador atribui, **usuário comum não cria cadastro novo** (403).
- **Membros antigos:** ficam sem número; editar os demais dados não é bloqueado. Nada é atribuído em massa.
- **Gerar próximo número:** desmarcado por padrão. Marcado, a tela mostra a sugestão (maior número puramente numérico já usado + 1, sempre com 4 dígitos: `0120 → 0121`; **sem nenhum número, começa em `0001`**; considera os números manuais e os de cadastros excluídos; alfanuméricos ficam fora da sequência). A **reserva é feita ao salvar**, dentro da transação, com `pg_advisory_xact_lock` + índice único. Nunca renumera cadastros existentes. Nenhuma migração é necessária para este formato.
- **Nunca altera sozinho:** membro que já tem número não é renumerado pela opção automática e o número não pode ser apagado (só trocado por outro).
- **Auditoria:** `membro_identificacao_atribuida` / `membro_identificacao_alterada` (valor anterior, novo, origem manual/automática, responsável, IP e data) e o diff em `membro_alterado` / `portal_ficha_aprovada`. A tabela `auditoria` continua imutável.
- **Portal do Membro:** o número nunca entra na ficha (não está em `PORTAL_EDITAVEIS`), mesmo que alguém tente enviá-lo.
- **Instalação:** `python app.py migrate` (aplica `024_identificacao_igreja.sql`: só **adiciona** coluna, CHECK e índice; não altera nenhum cadastro) e reinicie. Em produção (Neon) rode a migration **antes** de publicar o código.
- **Testes:** `python test_identificacao_unidade.py` (sem banco) e `python test_identificacao.py` (banco `_test`). Os testes antigos importam `_numid_teste.py`, atalho só de teste que injeta número nas criações antigas.

## 18. Carteirinhas (Fase 2)
Menu lateral **Carteirinhas** (depois de Membros), **somente Administrador** (item de menu, tela e todas as rotas `/api/carteirinhas/*` checadas no servidor com `@so_admin`). Segue as telas 1, 3 e 4 da especificação visual.
- **Indicadores (3):** Membros ativos, Com carteirinha, Sem carteirinha. "Membros ativos" = status *Ativo* + status da membresia *Membro* (mesma definição do cartão da tela de Membros; congregados, inativos e excluídos ficam de fora). Não há indicador de bloqueadas.
- **Lista:** Nome, Identificação, Congregação, Cargo (quem não tem cargo aparece como *Membro*) e Situação (*Com cartão* / *Sem cartão*). Filtros: nome ou identificação, congregação, cargo, situação (aplicam sozinhos, sem botão). Sem coluna de última emissão. Membro sem número aparece, com a caixa de seleção bloqueada.
- **Seleção:** individual, vários, e **Selecionar todos sem cartão** (respeita os filtros; ignora quem não tem número e avisa quantos ficaram de fora). A seleção é mantida ao trocar de página.
- **Gerar carteirinhas:** UM PDF para todos os selecionados, em folhas **A4**, até 4 pessoas por folha, com frente e verso lado a lado (30 membros = 8 folhas). Imprimir em **tamanho real (100%)**, um lado só, cortar, dobrar e plastificar. Exige membro ativo **e** número de identificação; se alguém selecionado não puder receber, **nada é gerado** e a mensagem diz quem e por quê.
- **Segunda via:** pela própria lista. Quem já tem cartão e é selecionado recebe segunda via (a tela pede confirmação). A situação continua *Com cartão*; o histórico guarda cada emissão (`emissao` / `segunda_via`).
- **Arquivos:** `Carteirinhas_AAAA_NNN.pdf` (numeração por ano, sem repetir, mesmo com geração simultânea). Ficam no PostgreSQL (`carteirinha_arquivos.pdf`, bytea): entram no backup e sobrevivem a reinício do Render. Histórico: arquivo, data e hora, quantidade, responsável; **baixar de novo** a qualquer momento. As tabelas `carteirinha_arquivos` e `carteirinha_emissoes` são permanentes (trigger impede alterar/apagar). A emissão guarda o número impresso e o tipo de cada membro (os membros incluídos ficam no banco e na auditoria; a tela mostra só o que o PDF de especificação mostra).
- **Auditoria:** `carteirinhas_geradas` (arquivo, quantidade, tipo, membros) e `carteirinha_arquivo_baixado`.
- **Modelo do cartão** (`carteirinha_pdf.py`): reprodução da arte oficial do cliente (CorelDRAW "Cartão - 0120"), nas medidas da arte, **90 x 61,3 mm** cada lado. **Frente:** `ADE - 0120`, logotipo com o globo, nome da igreja, foto 4:5 com moldura arredondada, cargo eclesiástico, nome, filiação (pai e mãe), data de nascimento, data de batismo, data de emissão e endereço na faixa azul. **Verso:** nome da igreja na faixa azul, avisos, logotipo ADE, versículo (1Pe 2:9) e assinatura do pastor presidente. A arte fica em `static/images/` (`carteirinha_fundo_frente.jpg`, `carteirinha_fundo_verso.jpg`, `carteirinha_logo_frente.png`, `carteirinha_logo_verso.png`) e as fontes livres equivalentes às da arte em `static/fonts/carteirinha/` (licenças em `licencas/`). Textos fixos (nome da igreja, endereço, pastor, avisos, versículo, prefixo `ADE`) ficam no dicionário `MODELO` do arquivo.
- **Instalação:** `pip install -r requirements.txt` (novo: `reportlab`, que traz o Pillow) e `python app.py migrate` (aplica `025_carteirinhas.sql`: só cria tabelas novas). Sem o reportlab, o resto do sistema funciona e a geração responde com uma mensagem clara.
- **Testes:** sem banco: `test_carteirinha_pdf.py`, `test_carteirinhas_rotas.py`. Com banco `_test`: `test_carteirinhas.py`. Todos entram em `python rodar_testes.py`.

## 19. Fotos: só no PostgreSQL, uma por membro, sem histórico
- **Onde ficam:** direto no banco (Neon/PostgreSQL), tabela `membro_foto` (`bytea`). Nada é gravado em disco e **não há serviço externo de imagens** (o Cloudflare R2 e o `boto3` foram removidos; nenhuma variável `R2_*` é usada). O backup do banco já contém as fotos.
- **Uma foto atual por membro:** trocar a foto sobrescreve a anterior; remover apaga a linha. Nada é copiado, nenhuma tabela guarda versões antigas. A auditoria registra só o *fato* (foto enviada, substituída ou removida), nunca a imagem.
- **Portal do Membro:** a foto enviada fica na ficha pendente (separada da foto oficial) até a Secretaria decidir. Ao **aprovar**, ela vira a foto atual do membro; ao **recusar** ou quando um novo envio **substitui** a ficha, a imagem é descartada. Nos três casos o próprio banco apaga a imagem da ficha (gatilho em `f_portal_ficha_protege`); texto, decisão e justificativa da ficha permanecem.
- **O que não mudou:** histórico cadastral do membro, documentos, auditoria geral, fichas do Portal (texto), carteirinhas já emitidas (cada PDF emitido é um documento e não é alterado).
- **Migration `026_fotos_sem_historico.sql`** (não altera as antigas): remove o arquivamento automático e a tabela `membro_foto_versoes` e passa a descartar a imagem das fichas decididas. Como **descarta dados**, ela se recusa a rodar sozinha quando há algo a descartar. Em produção:
  1. `python app.py verificar-fotos` (só leitura): lista quantas versões/imagens serão descartadas e avisa se existe algum impedimento.
  2. `python app.py backup` e `python app.py verificar-backup <arquivo>`.
  3. `python app.py migrate --confirmar-descarte-fotos`.
  Em banco novo ou sem nada a descartar, basta `python app.py migrate`. Tudo corre numa transação: se algo falhar, nada é alterado.
- **Cópias de segurança antigas** (e o histórico de recuperação do provedor) continuam com as fotos antigas até expirarem; o descarte vale para o banco atual.
- **Teste:** `python test_fotos.py` (banco `_test`; não precisa de nenhuma variável R2).
