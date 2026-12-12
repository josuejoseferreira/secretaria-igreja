# LGPD e segurança

## Fornecedor e separação entre clientes
Fornecedor e responsável técnico: **[preencher nome, documento e contato]**.
Cada igreja cliente tem **instalação própria** (serviço no Render, banco no Neon, `SECRET_KEY` e senha de suporte próprios).
Não coloque duas igrejas no mesmo banco: o sistema separa congregações de uma mesma igreja, não clientes diferentes.

## Dados tratados
Cadastro de membros e congregados (identificação, contato, documentos, fotos, histórico eclesiástico), ocorrências, fichas do portal e
contas de usuários. A filiação religiosa é **dado pessoal sensível** (art. 5º, II). Há também dados de crianças (apresentação, EBD ou cadastro),
que pedem cuidado específico (art. 14).

## Onde ficam
No PostgreSQL (Neon), inclusive fotos e PDFs de carteirinhas; a aplicação roda no Render. Backups também contêm dados pessoais.
Os provedores e a localização dos servidores devem constar no registro da instituição (verifique transferência internacional).

## Responsabilidades, acesso, credenciais e auditoria
Ver `SUPORTE_E_CONTROLE_DE_ACESSO.md`.

## Medidas técnicas existentes
- Contas individuais, perfis e restrição por congregação, verificados no servidor.
- Senhas somente como hash; bloqueio de conta, limite por IP e bloqueio de sessão por inatividade.
- Proteção CSRF, cabeçalhos de segurança e, em produção, cookie seguro e HSTS (`COOKIE_SECURE=1`).
- Não existe modo de acesso sem login.
- Auditoria imutável pela aplicação, preservação de registros e exclusões lógicas.
- Usuário restrito no banco, opcional (`ROLE_APLICACAO.sql`).
- Tela LGPD: finalidades e bases legais, pedidos dos titulares, conservação e incidentes.

## Incidentes
1. Conter: desativar a conta suspeita, trocar senhas e, se preciso, a `SECRET_KEY`.
2. Preservar auditoria e registros do provedor; registrar em LGPD > Incidentes.
3. O responsável técnico avisa a igreja sem demora.
4. A igreja (controladora) avalia o risco e a comunicação à ANPD e aos titulares (art. 48), nos prazos da regulamentação vigente.

## O que depende de cada parte
- **Implementado no sistema:** as medidas técnicas acima.
- **Recomendado:** verificação em duas etapas nos provedores, cópias de segurança periódicas com teste de restauração, revisão de acessos.
- **Contrato entre fornecedor e igreja:** papéis, sigilo, prazos de aviso, suporte, devolução e eliminação dos dados ao encerrar.
- **Operação da igreja:** bases legais, transparência aos titulares, atendimento de pedidos e quem pode acessar.

## Instalação limpa e dados anteriores
A instalação começa com banco vazio e a única conta `suporte`. Um banco de versão anterior não é reaproveitado nem alterado.
Ele continua contendo dados pessoais: a instituição deve decidir por quanto tempo guardá-lo, quem pode acessá-lo e quando eliminá-lo,
e registrar essa decisão. O mesmo vale para os backups antigos.

## Decisões que são da instituição
Bases legais, prazos de conservação, encarregado, contrato ou termo de confidencialidade com o suporte e avaliação de incidentes.
Este documento descreve medidas técnicas; não é parecer jurídico nem certificado de conformidade.
