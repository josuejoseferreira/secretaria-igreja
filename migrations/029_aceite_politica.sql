-- Ciência individual da Política de Privacidade (não é consentimento). Só inserção.
CREATE TABLE IF NOT EXISTS aceite_politica(
  id bigserial PRIMARY KEY,
  usuario_id int NOT NULL REFERENCES usuarios(id),
  versao text NOT NULL,
  texto_sha256 text NOT NULL,
  confirmado boolean NOT NULL CHECK (confirmado),
  confirmado_em timestamptz NOT NULL DEFAULT now(),
  UNIQUE (usuario_id, versao));
CREATE OR REPLACE FUNCTION f_aceite_imutavel() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'Confirmações da política são permanentes.'; END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS tg_aceite_imutavel ON aceite_politica;
CREATE TRIGGER tg_aceite_imutavel BEFORE UPDATE OR DELETE ON aceite_politica
  FOR EACH ROW EXECUTE FUNCTION f_aceite_imutavel();
