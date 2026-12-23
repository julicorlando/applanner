# ApPlanner Tattoo

Vertical para estúdios de tatuagem, no mesmo sistema e banco do ApPlanner, com domínio e visual próprios.

## Publicar
1. DNS: criar `tatoo.applanner.com.br` e `tattoo.applanner.com.br` apontando para o servidor do Coolify.
2. Coolify, serviço `web`: adicionar os dois domínios (HTTPS), mantendo os atuais.
3. Variáveis: `TATTOO_HOST=tatoo.applanner.com.br` e `TATTOO_ALIAS_HOSTS=tattoo.applanner.com.br`.
4. Fazer o deploy. O `bootstrap_application` aplica a migration `tattoo.0001_studio` e cria o plano `segment-tatuagem`.
5. Conferir o preço do plano em Master > Planos antes de divulgar.

Para usar `tattoo` como endereço principal, basta inverter os valores das duas variáveis.
Com `TATTOO_HOST` vazio, os domínios dos demais segmentos não mudam.

## IA do Master
Em Master > IA do Master (`/master/ia/assistente/`): resumo da plataforma, análise de uma empresa e legenda de divulgação. Usa só os provedores gerais, não consome a cota das empresas e envia apenas totais e nomes de empresas.

## Regras
- Empresa com categoria "tatuagem", "tattoo" ou "piercing" abre no `TATTOO_HOST` e usa também fila, comandas, comissões, caixa e estoque da barbearia.
- Orçamento: novo > respondido > aceito > agendado, ou não fechado. Alterar valores exige novo aceite.
- O cadastro do cliente só é criado ao agendar ou pedir a ficha, nunca pelo formulário público.
- Tatuador vê os próprios orçamentos e os que estão sem tatuador; recepção vê os da unidade; gestão vê todos.
- Ficha de saúde: respostas criptografadas, link de 30 dias, somente maiores de 18. A recepção vê se foi assinada, não as respostas. Cada leitura é auditada.
- Fotos de referência ficam em `media/private/` e só saem por tela autorizada. Fotos do portfólio são públicas.
- O sinal é apenas controle do orçamento; o recebimento deve ser lançado no Caixa.
