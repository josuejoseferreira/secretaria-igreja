-- CONTAS: arquitetura definitiva.
-- Vale apenas para instalação nova: um banco que já tenha contas é recusado e nada é alterado (a transação inteira é desfeita).
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM usuarios) THEN
    RAISE EXCEPTION 'Este banco já tem contas de uma instalação anterior. Use um banco novo e vazio (docs/IMPLANTACAO_RENDER.md). Nada foi alterado.';
  END IF;
END $$;

-- Logins não se repetem nem com outra combinação de maiúsculas.
CREATE UNIQUE INDEX ux_usuarios_login_minusculo ON usuarios (lower(login));

-- A conta de suporte é sempre 'suporte', 'Suporte técnico', Administrador e ativa.
ALTER TABLE usuarios ADD CONSTRAINT ck_usuarios_suporte CHECK (
  (lower(login) <> 'suporte' AND lower(btrim(nome)) NOT IN ('suporte técnico', 'suporte tecnico'))
  OR (login = 'suporte' AND nome = 'Suporte técnico' AND perfil = 'admin' AND ativo AND membro_id IS NULL));

-- ... e não pode ser renomeada (a exclusão já é impedida para qualquer usuário pela migration 018).
CREATE FUNCTION f_protege_suporte() RETURNS trigger AS $$
BEGIN
  IF OLD.login = 'suporte' AND NEW.login IS DISTINCT FROM OLD.login THEN
    RAISE EXCEPTION 'A conta de suporte técnico não pode ser renomeada.';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TRIGGER tg_usuarios_protege_suporte BEFORE UPDATE ON usuarios FOR EACH ROW EXECUTE FUNCTION f_protege_suporte();
