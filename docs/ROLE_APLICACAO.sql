-- ACESSO RESTRITO DO APLICATIVO AO BANCO (Etapa 8)
-- Objetivo: o aplicativo conecta com um usuário que NÃO pode apagar registros oficiais, esvaziar tabelas, desligar gatilhos
-- nem alterar tabelas de auditoria. Assim, mesmo que o aplicativo tenha uma falha, o banco continua protegendo os dados.
--
-- Como usar (como superusuário/dono do banco, uma vez; repita a parte "PERMISSÕES" depois de cada `python app.py migrate`):
--   1) Troque 'TROQUE-ESTA-SENHA' por uma senha forte e o nome do banco, se for diferente de "secretaria".
--   2) No .env:  DATABASE_URL        = usuário secretaria_app  (usado pelo aplicativo no dia a dia)
--                DATABASE_URL_DIRECT = usuário dono do banco     (usado SÓ pelo `python app.py migrate`)
--   3) Teste: o aplicativo deve funcionar normalmente e `DELETE FROM membros;` com o usuário secretaria_app deve ser negado.

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'secretaria_app') THEN
    CREATE ROLE secretaria_app LOGIN PASSWORD 'TROQUE-ESTA-SENHA' NOSUPERUSER NOCREATEDB NOCREATEROLE;
  END IF;
END $$;

-- PERMISSÕES
GRANT CONNECT ON DATABASE secretaria TO secretaria_app;
GRANT USAGE ON SCHEMA public TO secretaria_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO secretaria_app;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO secretaria_app;
REVOKE DELETE, TRUNCATE, REFERENCES, TRIGGER ON ALL TABLES IN SCHEMA public FROM secretaria_app;

-- Únicas exclusões físicas que o sistema precisa fazer (nenhuma é documento oficial):
--   agenda (compromissos, eventos, destaques), vínculos usuário-congregação, foto do membro (uma só por membro: trocar ou remover descarta a anterior; não há histórico de fotos)
--   e tabelas de controle de tentativas de acesso.
GRANT DELETE ON agenda_compromissos, agenda_eventos, agenda_destaques, usuario_congregacoes, membro_foto, login_falhas_ip, portal_falhas TO secretaria_app;

-- Tabelas de registro permanente: o aplicativo só INSERE (nem UPDATE).
REVOKE UPDATE ON auditoria, historico_membro, membro_acesso_log, membro_alteracoes, portal_config_log,
                 lgpd_solicitacao_andamentos, lgpd_incidente_andamentos, backups_registro, aceite_politica FROM secretaria_app;

-- Conferência: deve devolver 0 linhas para as tabelas oficiais
--   SELECT table_name FROM information_schema.role_table_grants
--    WHERE grantee = 'secretaria_app' AND privilege_type IN ('DELETE','TRUNCATE')
--      AND table_name IN ('membros','ocorrencias','lotes_ocorrencias','historico_ocorrencias','congregacoes','usuarios','auditoria');
