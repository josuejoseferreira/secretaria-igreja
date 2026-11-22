-- Etapa 8: integridade dos arquivos (fotos) e registro das operações de backup/restauração.
-- Só ADICIONA colunas, gatilhos e uma tabela. Nada é apagado.
ALTER TABLE membro_foto         ADD COLUMN IF NOT EXISTS sha256 text;
ALTER TABLE membro_foto_versoes ADD COLUMN IF NOT EXISTS sha256 text;
ALTER TABLE portal_fichas       ADD COLUMN IF NOT EXISTS foto_sha256 text;

-- A impressão digital (SHA-256) é calculada pelo próprio banco a cada gravação: ninguém precisa lembrar de preencher.
CREATE OR REPLACE FUNCTION f_foto_sha256() RETURNS trigger AS $$
BEGIN NEW.sha256 := encode(sha256(NEW.imagem), 'hex'); RETURN NEW; END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS tg_membro_foto_sha ON membro_foto;
CREATE TRIGGER tg_membro_foto_sha BEFORE INSERT OR UPDATE ON membro_foto FOR EACH ROW EXECUTE FUNCTION f_foto_sha256();
UPDATE membro_foto SET sha256 = encode(sha256(imagem), 'hex') WHERE sha256 IS NULL;

CREATE OR REPLACE FUNCTION f_ficha_foto_sha256() RETURNS trigger AS $$
BEGIN IF NEW.foto IS NOT NULL THEN NEW.foto_sha256 := encode(sha256(NEW.foto), 'hex'); END IF; RETURN NEW; END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS tg_portal_fichas_sha ON portal_fichas;
CREATE TRIGGER tg_portal_fichas_sha BEFORE INSERT ON portal_fichas FOR EACH ROW EXECUTE FUNCTION f_ficha_foto_sha256();

-- As versões arquivadas passam a guardar também a impressão digital da imagem
CREATE OR REPLACE FUNCTION f_membro_foto_arquivar() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    INSERT INTO membro_foto_versoes(membro_id, imagem, tipo, tamanho, foto_atualizada_em, operacao, sha256)
    VALUES (OLD.membro_id, OLD.imagem, OLD.tipo, OLD.tamanho, OLD.atualizado_em, 'removida', encode(sha256(OLD.imagem), 'hex'));
    RETURN OLD;
  END IF;
  IF NEW.imagem IS DISTINCT FROM OLD.imagem THEN
    INSERT INTO membro_foto_versoes(membro_id, imagem, tipo, tamanho, foto_atualizada_em, operacao, sha256)
    VALUES (OLD.membro_id, OLD.imagem, OLD.tipo, OLD.tamanho, OLD.atualizado_em, 'substituida', encode(sha256(OLD.imagem), 'hex'));
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

-- Registro permanente das operações de backup, verificação e teste de restauração
CREATE TABLE IF NOT EXISTS backups_registro(
  id            bigserial PRIMARY KEY,
  created_at    timestamptz NOT NULL DEFAULT now(),
  tipo          text NOT NULL CHECK (tipo IN ('backup', 'verificacao', 'teste_restauracao', 'verificacao_integridade')),
  arquivo       text,
  tamanho_bytes bigint,
  sha256        text,
  resultado     text NOT NULL CHECK (resultado IN ('sucesso', 'falha')),
  detalhes      text,
  executado_por text
);
CREATE INDEX IF NOT EXISTS ix_backups_registro ON backups_registro(tipo, created_at DESC);
DROP TRIGGER IF EXISTS tg_backups_registro_imutavel ON backups_registro;
CREATE TRIGGER tg_backups_registro_imutavel BEFORE UPDATE OR DELETE ON backups_registro FOR EACH ROW EXECUTE FUNCTION f_registro_permanente();
