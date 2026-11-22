# Mapa de conformidade: o que foi pedido x o que foi feito x onde é testado

> Documento técnico de apoio. **Não é parecer jurídico.** Bases legais, prazos de conservação e modelos de comunicação devem ser validados pela instituição com assessoria jurídica/encarregado.

## Regra das cinco tentativas
| Pedido | Implementação | Teste (`test_seguranca.py`) |
|---|---|---|
| 5 erros bloqueiam; 4 não | `_falha_senha_conta` (UPDATE atômico, qualquer perfil) | itens 1 e 2 |
| Sem desbloqueio por tempo | coluna `bloqueado` (migration 016), sem expiração | itens 3 e 4 |
| Só admin desbloqueia, no servidor | `POST /api/usuarios/<id>/desbloquear` (`@so_admin`) | itens 5, 6, 7 |
| Desbloqueio, tentativas e histórico na auditoria | tabela `auditoria` imutável (017) | itens 8 e 9 |
| Trocar a senha não desbloqueia | removido o reset de `_emitir_credenciais` | item 10 |
| Conta desativada não entra | `ativo` + sessão derrubada | item 11 |
| Limite por origem (IP), 5 falhas | `login_falhas_ip` (016); Portal: `portal_falhas.ip` (020) | testes de IP e do portal |
| Não revelar contas existentes | mesma mensagem e tempo para qualquer falha | teste "mesma mensagem" |
| Recuperação da única conta admin | `python app.py desbloquear <login>` (auditado) | teste da recuperação técnica |
| Alertas para o secretário | `GET /api/seguranca/alertas` + tela Auditoria | teste de alertas |

## LGPD, auditoria e preservação
| Pedido | Implementação |
|---|---|
| Finalidades e bases legais (sem consentimento automático) | tela LGPD → Finalidades: nascem como *proposta*; validar exige base e justificativa (021) |
| Direitos do art. 18 com protocolo, responsável, decisão | LGPD → Direitos dos titulares (`SOL-AAAA-NNNNN`), andamentos imutáveis, cópia dos dados após conferir identidade |
| Retenção sem inventar prazos | LGPD → Conservação: tudo "a definir"; marcadores de arquivamento/revisão/bloqueio administrativo por cadastro |
| Incidentes com decisão sobre ANPD/titulares | LGPD → Incidentes (`INC-AAAA-NNNNN`), prazo de 3 dias úteis (ref.), registro permanente |
| Auditoria completa e protegida | `auditoria` com trigger de imutabilidade; filtra senhas/tokens; tela Auditoria |
| Nenhuma exclusão definitiva | triggers `*_sem_exclusao` (018, 019, 021); rotas de exclusão são lógicas; congregação só inativa; foto arquiva versões; restauração autorizada |
| Portal com aprovação | `portal_fichas` (019): pendente → aprovada/recusada, versão anterior e justificativa preservadas |
| Segurança de arquivos e backup | 022 (SHA-256 das fotos, registro de backups), `python app.py backup/verificar-backup/testar-restauracao/verificar-integridade`, `docs/BACKUP_E_RESTAURACAO.md`, `docs/ROLE_APLICACAO.sql` |
| Sessões e cabeçalhos | trava após 15 min (senha para reabrir), CSP, X-Frame-Options, nosniff, HSTS (com HTTPS), `no-store`; senha com letras e números; Argon2id (com `argon2-cffi`) |

## Os 15 testes obrigatórios
Os itens 1 a 15 do roteiro estão em `test_seguranca.py` (cada linha de teste começa com o número do item). Os demais cobrem as regressões (`rodar_testes.py` executa todos).
O item 14 (fichas pendentes não alteram o cadastro) e o 15 (funcionalidades anteriores) também são exercitados por `test_portal_membro.py`, `test_portal_codigo.py`, `test_ocorrencias.py`, `test_membros*.py`, `test_agenda.py` e `test_usuarios.py`.

## Pendências e limitações conhecidas (decisões da instituição ou trabalho futuro)
- **Autenticação em dois fatores:** avaliada, **não implementada**. Recomendação: TOTP (app autenticador) para administradores, com códigos de recuperação; o bloqueio permanente e o comando técnico de desbloqueio já cobrem o risco de ficar sem acesso.
- **Recuperação de senha:** não há e-mail no sistema; a recuperação é feita pelo administrador (senha temporária com troca obrigatória), sem desbloquear a conta automaticamente.
- **CSP:** ainda usa `'unsafe-inline'` porque as telas têm script/estilo dentro do HTML. Melhoria futura: mover para arquivos e usar nonces.
- **Bases legais e prazos:** propostas/“a definir” até a validação jurídica; o cálculo de prazos de incidente ignora feriados.
- **Eliminação/anonimização:** não automática (por pedido). Se a decisão do titular for eliminar/anonimizar, execute por procedimento técnico autorizado e descreva na solicitação.
- **Agenda:** compromissos e eventos continuam com exclusão física (não são documentos oficiais); inclua no bloqueio se a instituição entender diferente.
- **Backup:** feito por linha de comando; criptografia do arquivo depende do disco/pasta; teste de restauração recomendado a cada 90 dias.
- **Arquivos enviados:** só fotos (JPEG/PNG/WebP validadas por assinatura, até 2 MB). Não há outro upload; se surgirem anexos/documentos digitalizados, repetir esta análise (tipos, tamanho, varredura de malware, armazenamento privado).
- **Limpeza do projeto:** as pastas `backup/` e `_legado/` guardam cópias do código **antigo** (sem estas proteções). Não as publique; remova-as do deploy quando julgar seguro.
- **Scripts de exemplo** (`gerar_*_exemplo.py --limpar`) deixam de funcionar de propósito, pois apagam registros.
- **Credenciais:** troque a senha do administrador (`python app.py senha`), defina `TRUST_PROXY=1` e `COOKIE_SECURE=1` no Render e nunca envie o `.env`.
