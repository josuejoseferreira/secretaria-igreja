-- CARTEIRINHAS (Fase 2): histórico dos arquivos PDF gerados e dos membros incluídos em cada um.
-- Só CRIA tabelas novas; nenhum dado existente é tocado. Os registros são PERMANENTES (não podem ser alterados nem apagados),
-- como a auditoria: o histórico de emissões nunca é perdido e o PDF pode ser baixado de novo quando quiserem.
--
-- O PDF fica no próprio PostgreSQL (bytea), como as fotos: entra no backup, sobrevive a reinício e a troca de servidor
-- (o disco do Render é temporário). "Com carteirinha" = o membro aparece em pelo menos uma emissão.

CREATE TABLE IF NOT EXISTS carteirinha_arquivos(
  id           serial PRIMARY KEY,
  nome_arquivo text        NOT NULL,                       -- Carteirinhas_2026_001.pdf
  pdf          bytea       NOT NULL,
  tamanho      int         NOT NULL CHECK (tamanho > 0),
  quantidade   int         NOT NULL CHECK (quantidade > 0), -- membros incluídos
  paginas      int         NOT NULL CHECK (paginas > 0),    -- frente + verso de cada membro
  tipo         text        NOT NULL CHECK (tipo IN ('emissao','segunda_via','mista')),
  usuario_id   int,
  usuario_nome text        NOT NULL,                        -- responsável (nome no momento da emissão)
  criado_em    timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_carteirinha_arquivos_nome ON carteirinha_arquivos(nome_arquivo);
CREATE INDEX IF NOT EXISTS ix_carteirinha_arquivos_data ON carteirinha_arquivos(criado_em DESC, id DESC);

CREATE TABLE IF NOT EXISTS carteirinha_emissoes(
  id                    serial PRIMARY KEY,
  arquivo_id            int         NOT NULL REFERENCES carteirinha_arquivos(id),
  membro_id             int         NOT NULL REFERENCES membros(id),
  tipo                  text        NOT NULL CHECK (tipo IN ('emissao','segunda_via')),
  numero_identificacao  text        NOT NULL,               -- número impresso naquela carteirinha (o do momento da emissão)
  criado_em             timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_carteirinha_emissoes_arquivo_membro ON carteirinha_emissoes(arquivo_id, membro_id);
CREATE INDEX IF NOT EXISTS ix_carteirinha_emissoes_membro ON carteirinha_emissoes(membro_id);

DROP TRIGGER IF EXISTS tg_carteirinha_arquivos_imutavel ON carteirinha_arquivos;
CREATE TRIGGER tg_carteirinha_arquivos_imutavel BEFORE UPDATE OR DELETE ON carteirinha_arquivos
  FOR EACH ROW EXECUTE FUNCTION f_registro_permanente();
DROP TRIGGER IF EXISTS tg_carteirinha_emissoes_imutavel ON carteirinha_emissoes;
CREATE TRIGGER tg_carteirinha_emissoes_imutavel BEFORE UPDATE OR DELETE ON carteirinha_emissoes
  FOR EACH ROW EXECUTE FUNCTION f_registro_permanente();
