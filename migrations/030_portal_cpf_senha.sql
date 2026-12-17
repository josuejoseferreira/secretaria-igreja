-- Portal do Membro: liberação por CPF e senha individual para alterações. Só ADICIONA tabelas.
CREATE TABLE IF NOT EXISTS portal_liberacoes(
  id bigserial PRIMARY KEY,
  cpf text NOT NULL,
  liberado_em timestamptz NOT NULL DEFAULT now(),
  liberado_por int NOT NULL REFERENCES usuarios(id),
  liberado_por_nome text NOT NULL,
  encerrado_em timestamptz,
  encerrado_por int REFERENCES usuarios(id),
  encerrado_por_nome text
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_portal_liberacao_aberta ON portal_liberacoes(cpf) WHERE encerrado_em IS NULL;
DROP TRIGGER IF EXISTS tg_portal_liberacoes_sem_exclusao ON portal_liberacoes;
CREATE TRIGGER tg_portal_liberacoes_sem_exclusao BEFORE DELETE ON portal_liberacoes FOR EACH ROW EXECUTE FUNCTION f_bloqueia_exclusao();

CREATE TABLE IF NOT EXISTS portal_senhas(
  membro_id int PRIMARY KEY REFERENCES membros(id),
  senha_hash text,                       -- nulo = revogada
  versao int NOT NULL DEFAULT 1,         -- sobe a cada redefinição/revogação (derruba sessões)
  falhas int NOT NULL DEFAULT 0,         -- 5 seguidas bloqueiam até a Secretaria redefinir
  gerada_em timestamptz NOT NULL DEFAULT now(),
  gerada_por_nome text NOT NULL
);
