# Checklist para nova instalação
Cada igreja tem instalação, banco, política e documentos próprios. Nunca reaproveite dados de outra.

- [ ] Dados cadastrais (nome, CNPJ, endereço, representante)
- [ ] Logotipo (`static/images/logo-ade.webp`) e nome no texto alternativo
- [ ] E-mail institucional e canal dos titulares
- [ ] Responsável pelo atendimento de privacidade
- [ ] Conta própria no Render
- [ ] Projeto próprio no Neon e banco independente
- [ ] Variáveis de ambiente conforme `.env.example`, com `SECRET_KEY` e senha de suporte novas
- [ ] Domínio, se houver, e HTTPS com `COOKIE_SECURE=1`
- [ ] `python app.py migrate`, conta de suporte e administrador da igreja
- [ ] Política própria em `docs/POLITICA_DE_PRIVACIDADE.md`, a partir do modelo
- [ ] Carteirinha e outros dados fixos da igreja anterior revisados
- [ ] Contrato, acordo de dados e termos de confidencialidade
- [ ] Testes de login, primeiro acesso, ciência e permissões
- [ ] Teste de backup e restauração, conforme os recursos contratados
- [ ] Termo de entrega e aceite assinado
