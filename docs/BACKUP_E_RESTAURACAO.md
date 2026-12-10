# Backup, restauração e proteção dos arquivos

## O que é protegido
- O banco PostgreSQL guarda **tudo**: cadastros, histórico, ocorrências, auditoria, fichas do portal, LGPD **e as fotos** (ficam no banco, não em pasta pública).
  Por isso **um backup do banco é também o backup dos documentos/fotos**.
- Não existe pasta de uploads exposta: as fotos só saem por rotas que exigem login e permissão. A pasta `static/` contém só CSS/JS/imagens do sistema.
- Fotos aceitas: JPEG, PNG ou WebP, validadas pelo conteúdo real (não só pela extensão), até 2 MB.
- **Uma foto por membro, sem histórico:** trocar ou remover a foto descarta a anterior de vez (nenhuma cópia, nenhuma tabela de versões); nenhuma foto vai para disco ou serviço externo. A foto enviada pelo Portal fica na ficha só até a Secretaria aprovar ou recusar; ao decidir, o banco apaga a imagem da ficha.
- **Integridade:** o banco calcula o SHA-256 de cada foto ao gravar. `python app.py verificar-integridade` confere se alguma foi alterada.
- **Atenção — cópias de segurança antigas:** backups feitos **antes** da migration `026_fotos_sem_historico.sql` (e o histórico de recuperação do provedor, ex.: Neon) ainda contêm as fotos antigas até expirarem. O descarte vale para o banco atual; ele não reescreve cópias já feitas. Se for preciso eliminá-las também, apague esses backups conforme a política de conservação.

## Fazer o backup (no servidor ou no computador da Secretaria)
    python app.py backup          (no Windows: duplo clique em backup_banco.bat)
Gera `copias_banco/secretaria_AAAAMMDD_HHMMSS.dump` + arquivo `.sha256`, com permissão restrita, e registra a operação (tela LGPD → Backup).
- **Frequência sugerida:** diária. Agende no Agendador de Tarefas do Windows (ou `cron`) executando `backup_banco.bat`/`python app.py backup`.
- **Cópia externa:** guarde uma cópia fora do computador (HD externo ou nuvem), em local com acesso restrito e **disco/pasta criptografado**. O arquivo contém dados pessoais sensíveis e hashes de senha.
- O sistema **não apaga cópias antigas sozinho**. Defina a política de descarte junto com a de conservação (tela LGPD → Conservação).
- Em hospedagem gerenciada (Neon/Render), mantenha também o backup do próprio provedor; confira o plano contratado (prazo e restauração pontual).

## Verificar e testar a restauração
    python app.py verificar-backup "copias_banco\arquivo.dump"
    python app.py testar-restauracao "copias_banco\arquivo.dump"
- `verificar-backup` confere o SHA-256 e se o arquivo é legível.
- `testar-restauracao` restaura em um banco **separado** cujo nome termina em `_restore_test` (defina `RESTORE_TEST_DATABASE_URL` no `.env`; o comando recusa o banco de produção)
  e confere registros, gatilhos de proteção, migrations e integridade das fotos. **Teste pelo menos a cada 90 dias** e depois de mudanças grandes.

## Restaurar de verdade (emergência)
1. Pare o sistema. Faça um backup do estado atual (mesmo corrompido) antes de qualquer coisa.
2. Crie um banco novo e vazio e restaure: `pg_restore --no-owner -d secretaria_novo copias_banco\arquivo.dump`.
3. Aponte a `DATABASE_URL` para o banco restaurado, rode `python app.py check` e confira o sistema.
4. Registre o incidente na tela LGPD → Incidentes, se houve perda ou exposição de dados.

## Acesso restrito ao banco
Use `docs/ROLE_APLICACAO.sql`: o aplicativo passa a conectar com um usuário que **não pode apagar** registros oficiais nem alterar a auditoria
(`DATABASE_URL` = usuário do aplicativo; `DATABASE_URL_DIRECT` = dono, usado só em `python app.py migrate`).
Os gatilhos do banco já bloqueiam exclusões, mas o dono do banco pode desligá-los; por isso o aplicativo não deve usar o usuário dono.

## Limitações
- O backup é feito por linha de comando de propósito: baixar um backup pelo navegador exporia todos os dados.
- A criptografia do arquivo de backup depende do disco/pasta onde ele é guardado (ex.: BitLocker). O sistema não criptografa o `.dump`.
