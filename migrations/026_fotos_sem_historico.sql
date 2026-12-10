-- FOTOS SEM HISTÓRICO: o membro passa a ter UMA foto atual. Foto substituída ou removida é descartada de vez.
-- Esta migration DESCARTA dados (versões antigas de fotos). Por isso ela se recusa a rodar sozinha quando há algo a descartar:
--   1) confira o que será removido:   python app.py verificar-fotos
--   2) faça e verifique o backup:     python app.py backup   /   python app.py verificar-backup <arquivo>
--   3) só então aplique:              python app.py migrate --confirmar-descarte-fotos
-- Em banco sem versões antigas nem fichas decididas com foto (instalação nova, testes) ela roda normalmente, sem a confirmação.
-- Tudo corre numa única transação: se qualquer verificação falhar, NADA é alterado.
-- As migrations 009, 018 e 022 não foram modificadas. Não toca em membros, histórico cadastral, documentos, auditoria,
-- carteirinhas emitidas nem na foto ATUAL de cada membro.

DO $$
DECLARE
  n_ref_atual int; n_ref_pend int; n_versoes int; n_fichas int;
BEGIN
  -- Fotos que ficaram só como referência externa (formato antigo do armazenamento externo): sem o serviço externo elas
  -- não abririam mais. Se existir alguma, a migration para ANTES de mexer em qualquer coisa.
  SELECT count(*) INTO n_ref_atual FROM membro_foto WHERE substring(imagem FROM 1 FOR 6) = '\x0052323a313a'::bytea;
  SELECT count(*) INTO n_ref_pend  FROM portal_fichas WHERE situacao = 'pendente' AND foto IS NOT NULL AND substring(foto FROM 1 FOR 6) = '\x0052323a313a'::bytea;
  IF n_ref_atual + n_ref_pend > 0 THEN
    RAISE EXCEPTION 'Existem % foto(s) atual(is) e % foto(s) de ficha pendente gravadas como referência a armazenamento externo. Elas precisam voltar ao banco antes desta migration. Nada foi alterado.', n_ref_atual, n_ref_pend;
  END IF;

  SELECT count(*) INTO n_versoes FROM membro_foto_versoes;
  SELECT count(*) INTO n_fichas  FROM portal_fichas WHERE situacao <> 'pendente' AND foto IS NOT NULL;
  IF (n_versoes > 0 OR n_fichas > 0) AND coalesce(current_setting('app.confirmar_descarte_fotos', true), '') <> 'sim' THEN
    RAISE EXCEPTION 'Esta migration descartará % versão(ões) antiga(s) de foto de membro e a foto de % ficha(s) do Portal já decidida(s). Nada foi alterado. Confira com "python app.py verificar-fotos", faça o backup e rode "python app.py migrate --confirmar-descarte-fotos".', n_versoes, n_fichas;
  END IF;
END $$;

-- 1) Foto do membro: acaba o arquivamento automático (substituir = sobrescrever; remover = apagar).
DROP TRIGGER IF EXISTS tg_membro_foto_arquivar ON membro_foto;
DROP FUNCTION IF EXISTS f_membro_foto_arquivar();

-- 2) Acaba a tabela de versões (com seu gatilho de imutabilidade e índice).
DROP TABLE IF EXISTS membro_foto_versoes;

-- 3) Ficha do Portal: a foto enviada fica guardada SÓ enquanto a ficha está pendente. Ao ser aprovada, recusada ou substituída,
--    o próprio banco apaga a imagem da ficha (a foto aprovada já é a foto atual do membro; a recusada não deve ficar guardada).
--    O resto da ficha continua imutável e a ficha decidida continua sem poder ser alterada ou apagada.
CREATE OR REPLACE FUNCTION f_portal_ficha_protege() RETURNS trigger AS $$
BEGIN
  IF OLD.situacao <> 'pendente' THEN
    -- ficha já decidida: a única mudança aceita é descartar a imagem
    IF (to_jsonb(NEW) - 'foto' - 'foto_tipo' - 'foto_sha256') IS DISTINCT FROM (to_jsonb(OLD) - 'foto' - 'foto_tipo' - 'foto_sha256')
       OR (NEW.foto IS NOT NULL AND NEW.foto IS DISTINCT FROM OLD.foto) THEN
      RAISE EXCEPTION 'Ficha já decidida não pode ser alterada.';
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.dados IS DISTINCT FROM OLD.dados OR NEW.tipo <> OLD.tipo OR NEW.membro_id IS DISTINCT FROM OLD.membro_id
     OR NEW.remover_foto <> OLD.remover_foto OR NEW.enviada_em <> OLD.enviada_em OR NEW.enviada_por_nome <> OLD.enviada_por_nome
     OR (NEW.situacao = 'pendente' AND NEW.foto IS DISTINCT FROM OLD.foto)
     OR (NEW.situacao <> 'pendente' AND NEW.foto IS NOT NULL AND NEW.foto IS DISTINCT FROM OLD.foto) THEN
    RAISE EXCEPTION 'O conteúdo enviado pelo membro não pode ser alterado.';
  END IF;
  IF NEW.situacao <> 'pendente' THEN   -- decisão tomada: a imagem não precisa mais ficar guardada
    NEW.foto := NULL; NEW.foto_tipo := NULL; NEW.foto_sha256 := NULL;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

-- 4) Fichas JÁ decididas: descarta a imagem (o texto, a decisão e a justificativa ficam como estão).
UPDATE portal_fichas SET foto = NULL, foto_tipo = NULL, foto_sha256 = NULL WHERE situacao <> 'pendente' AND foto IS NOT NULL;
