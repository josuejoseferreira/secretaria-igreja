-- CONTAS: arquitetura definitiva.
-- Compatível com instalações existentes.

-- Logins não se repetem nem com outra combinação de maiúsculas.
CREATE UNIQUE INDEX IF NOT EXISTS ux_usuarios_login_minusculo
ON usuarios (lower(login));

-- A conta de suporte é sempre 'suporte', 'Suporte técnico',
-- Administrador e ativa.
DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'ck_usuarios_suporte'
      AND conrelid = 'usuarios'::regclass
  ) THEN
    ALTER TABLE usuarios ADD CONSTRAINT ck_usuarios_suporte CHECK (
      (lower(login) <> 'suporte'
       AND lower(btrim(nome)) NOT IN ('suporte técnico', 'suporte tecnico'))
      OR
      (login = 'suporte'
       AND nome = 'Suporte técnico'
       AND perfil = 'admin'
       AND ativo
       AND membro_id IS NULL)
    );
  END IF;
END $$;

-- A conta de suporte não pode ser renomeada.
CREATE OR REPLACE FUNCTION f_protege_suporte() RETURNS trigger AS $$
BEGIN
  IF OLD.login = 'suporte' AND NEW.login IS DISTINCT FROM OLD.login THEN
    RAISE EXCEPTION 'A conta de suporte técnico não pode ser renomeada.';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tg_usuarios_protege_suporte ON usuarios;

CREATE TRIGGER tg_usuarios_protege_suporte
BEFORE UPDATE ON usuarios
FOR EACH ROW EXECUTE FUNCTION f_protege_suporte();