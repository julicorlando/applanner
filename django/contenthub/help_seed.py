"""Tutoriais iniciais da central de ajuda (o Master pode editar depois)."""

FIN = "/app/clinica/financeiro/"

ARTICLES = [
    {
        "slug": "abrir-caixa", "sort_order": 10, "audience": "clinic",
        "title": "Como abrir o caixa do dia",
        "summary": "A clínica tem um caixa só por dia. Abra com o fundo de troco que já está na gaveta.",
        "keywords": "abrir caixa, iniciar caixa, começar o dia, fundo de troco, troco, caixa da clínica",
        "steps": "No menu, clique em Financeiro e depois em Caixa do dia.\n"
                 "Clique em \"+ Abrir caixa\".\n"
                 "Em \"Fundo de troco em dinheiro (R$)\", digite quanto já tem na gaveta (pode ser 0).\n"
                 "Clique em \"Abrir caixa\". Pronto: os recebimentos do dia entram nele.",
        "tip": "Se esquecer de abrir, o caixa é criado sozinho no primeiro recebimento do dia.",
        "url_name": "clinic-cash-panel", "url_label": "Abrir o Caixa do dia", "contexts": FIN,
    },
    {
        "slug": "lancar-recebimento", "sort_order": 12, "audience": "clinic",
        "title": "Como lançar o pagamento de um paciente no caixa",
        "summary": "Lance na folha do caixa, escolhendo o paciente, o profissional e quanto fica para o dentista e para a clínica.",
        "keywords": "lançar pagamento, receber, recebimento, paciente pagou, entrada, lançar no caixa, folha do caixa, cobrar",
        "steps": "Abra Financeiro e clique em \"Abrir folha e lançar\" no caixa de hoje.\n"
                 "Em \"Lançar atendimento / recebimento\", escolha o Paciente.\n"
                 "Escolha o \"Dentista / profissional\" que atendeu.\n"
                 "Preencha \"Dentista (R$)\" e \"Consultório (R$)\" com a parte de cada um.\n"
                 "Escolha a \"Forma de pagamento\" (dinheiro, Pix ou cartão).\n"
                 "Clique em \"Lançar no caixa\".",
        "tip": "Também dá para receber direto no prontuário do paciente, na caixa \"Receber pagamento\".",
        "url_name": "clinic-finance-desk", "url_label": "Ir para o Financeiro", "contexts": FIN,
    },
    {
        "slug": "dividir-dentista-clinica", "sort_order": 14, "audience": "clinic",
        "title": "Como dividir o valor entre dentista e clínica (ex.: 50% / 50%)",
        "summary": "Cada lançamento tem dois campos: a parte do dentista e a parte da clínica (consultório).",
        "keywords": "dividir, divisão, porcentagem, 50%, metade, repasse, parte do dentista, parte da clínica, comissão",
        "steps": "Na folha do caixa, comece um lançamento normal (paciente e profissional).\n"
                 "Calcule a divisão. Ex.: pagou R$ 80 com 50%/50% → R$ 40 e R$ 40.\n"
                 "Digite a parte do dentista em \"Dentista (R$)\".\n"
                 "Digite a parte da clínica em \"Consultório (R$)\".\n"
                 "Escolha a forma de pagamento e clique em \"Lançar no caixa\".",
        "tip": "O fechamento mostra automaticamente quanto ficou para cada profissional e para a clínica.",
        "url_name": "clinic-finance-desk", "url_label": "Ir para o Financeiro", "contexts": FIN,
    },
    {
        "slug": "duas-formas-pagamento", "sort_order": 16, "audience": "clinic",
        "title": "Paciente pagou em duas formas (parte em dinheiro, parte no Pix)",
        "summary": "Use a opção \"Pagou em duas formas?\" no mesmo lançamento.",
        "keywords": "duas formas, dois pagamentos, dinheiro e pix, parte pix, parte dinheiro, dividir pagamento, misto, cartão e dinheiro",
        "steps": "Na folha do caixa (ou em Receber pagamento no prontuário), preencha o lançamento com o valor total.\n"
                 "Em \"Forma de pagamento\", escolha a primeira forma (ex.: Dinheiro).\n"
                 "Clique em \"Pagou em duas formas? (ex.: parte em dinheiro, parte no Pix)\".\n"
                 "Escolha a \"Segunda forma\" e digite quanto foi pago nela.\n"
                 "Clique em \"Lançar no caixa\". O sistema separa as duas linhas sozinho.",
        "tip": "Ex.: pagou R$ 50 em dinheiro e R$ 30 no Pix → total R$ 80, segunda forma Pix com R$ 30.",
        "url_name": "clinic-finance-desk", "url_label": "Ir para o Financeiro", "contexts": FIN,
    },
    {
        "slug": "fechar-caixa", "sort_order": 18, "audience": "clinic",
        "title": "Como fechar o caixa no fim do dia",
        "summary": "Confira o dinheiro da gaveta, o Pix e o cartão, e feche o caixa da clínica.",
        "keywords": "fechar caixa, fechamento, encerrar o dia, conferir caixa, conferência, diferença, sobra, falta",
        "steps": "Abra Financeiro e depois Caixa do dia.\n"
                 "Clique em \"Fechar caixa\".\n"
                 "Conte o dinheiro da gaveta e digite o valor contado.\n"
                 "Confira os totais de Pix e de Cartão e digite os valores.\n"
                 "Veja a coluna de diferença; se houver, escreva o motivo na observação.\n"
                 "Clique em \"Fechar caixa\".",
        "tip": "Depois de fechado, só o gestor consegue reabrir ou corrigir.",
        "url_name": "clinic-cash-panel", "url_label": "Abrir o Caixa do dia", "contexts": FIN,
    },
    {
        "slug": "lancar-despesa", "sort_order": 20, "audience": "clinic",
        "title": "Como lançar uma despesa (inclusive em outra data)",
        "summary": "Despesas pagas entram no Financeiro, em \"Lançar despesa\", e podem ter a data escolhida.",
        "keywords": "despesa, gasto, conta paga, pagar conta, saída, compra, data da despesa, despesa atrasada, outra data",
        "steps": "Abra Financeiro e vá até \"Lançar despesa\".\n"
                 "Em \"Data da despesa\", escolha o dia (deixe em branco para hoje).\n"
                 "Escolha o \"Tipo de despesa\" e, se for o caso, de qual profissional é.\n"
                 "Escreva a descrição, o valor e a forma de pagamento.\n"
                 "Marque \"Confirmo que esta despesa foi efetivamente paga\".\n"
                 "Clique em \"Registrar gasto pago\".",
        "tip": "Se pagou em duas formas, preencha \"Segunda forma (opcional)\" e o valor dela.",
        "url_name": "clinic-finance-desk", "url_label": "Lançar despesa", "contexts": FIN,
    },
    {
        "slug": "pagamento-protetico", "sort_order": 22, "audience": "dental",
        "title": "Como lançar o pagamento do protético",
        "summary": "Há um atalho \"Pagamento do protético\" na área de despesas.",
        "keywords": "protético, protetico, prótese, laboratório, pagar protético, despesa protético",
        "steps": "Abra Financeiro e vá até \"Lançar despesa\".\n"
                 "Clique no botão \"Pagamento do protético\" (o tipo já vem escolhido).\n"
                 "Escolha o dentista, se a despesa for de um profissional.\n"
                 "Digite descrição, valor e forma de pagamento (pode usar duas formas).\n"
                 "Confirme e clique em \"Registrar gasto pago\".",
        "tip": "", "url_name": "clinic-finance-desk", "url_label": "Ir para o Financeiro", "contexts": FIN,
    },
    {
        "slug": "sangria", "sort_order": 24, "audience": "clinic",
        "title": "Como registrar uma retirada de dinheiro (sangria)",
        "summary": "Retirada não é gasto: é dinheiro que saiu da gaveta (para o banco, o sócio ou o dentista).",
        "keywords": "sangria, retirada, tirar dinheiro, retirar, levar dinheiro, depósito, banco, dentista levou",
        "steps": "Abra Financeiro e clique em \"Registrar retirada (sangria)\".\n"
                 "Se o dinheiro foi para um profissional, escolha quem.\n"
                 "Digite o valor, a forma e quem retirou.\n"
                 "Escolha o destino e marque a confirmação.\n"
                 "Clique em \"Registrar retirada\".",
        "tip": "Só o gestor pode editar ou apagar uma sangria depois, na folha do caixa.",
        "url_name": "clinic-finance-desk", "url_label": "Registrar retirada", "contexts": FIN,
    },
    {
        "slug": "cancelar-despesa", "sort_order": 26, "audience": "clinic", "managers_only": True,
        "title": "Como cancelar uma despesa lançada errada",
        "summary": "O gestor cancela a despesa na folha do caixa daquele dia.",
        "keywords": "cancelar despesa, apagar despesa, despesa errada, excluir gasto, estornar despesa, remover despesa",
        "steps": "Abra a folha do caixa do dia da despesa (Financeiro → Caixa do dia → escolha a data).\n"
                 "Em \"Despesas pagas neste caixa\", ache a despesa.\n"
                 "Clique em \"Cancelar despesa\" e escreva o motivo.\n"
                 "Confirme. A despesa sai dos totais e fica registrada como cancelada.",
        "tip": "Para apagar um caixa inteiro, cancele antes todas as despesas dele.",
        "url_name": "clinic-cash-days", "url_label": "Ver caixas por data", "contexts": FIN,
    },
    {
        "slug": "reabrir-caixa", "sort_order": 28, "audience": "clinic", "managers_only": True,
        "title": "Como reabrir ou corrigir um caixa já fechado",
        "summary": "O gestor pode reabrir o caixa ou abrir uma correção na folha do dia.",
        "keywords": "reabrir caixa, caixa fechado, corrigir caixa, errei no fechamento, abrir de novo, correção, apagar caixa",
        "steps": "Abra a folha do caixa do dia (Financeiro → Caixa do dia → escolha a data → Ver folha).\n"
                 "Clique em \"Reabrir caixa\", escreva o motivo e clique em \"Reabrir\".\n"
                 "Faça as correções e feche o caixa de novo.\n"
                 "Se preferir só corrigir uma linha, use \"Abrir correção (gestor)\".",
        "tip": "A recepção pode pedir autorização ao gestor pelo botão \"Solicitar autorização ao gestor\".",
        "url_name": "clinic-cash-days", "url_label": "Ver caixas por data", "contexts": FIN,
    },
    {
        "slug": "erro-lancamento", "sort_order": 30, "audience": "clinic",
        "title": "Lancei errado: como editar ou apagar uma linha do caixa",
        "summary": "Enquanto o caixa está aberto, use Editar na linha. Para apagar, peça ao gestor.",
        "keywords": "errei, errei o valor, valor errado, editar lançamento, corrigir lançamento, apagar linha, lancei errado, erro no caixa, valor errado, excluir lançamento",
        "steps": "Abra a folha do caixa do dia.\n"
                 "Na linha errada, clique em \"Editar\", corrija e salve com o motivo.\n"
                 "Para tirar a linha, clique em \"Pedir para apagar\" (recepção) ou \"Apagar\" (gestor).\n"
                 "Linhas anuladas ficam escondidas: clique no número (Nº) para ver.",
        "tip": "A numeração (Nº) é por paciente: um erro não muda o número da sequência.",
        "url_name": "clinic-cash-sheet", "url_label": "Abrir a folha do caixa", "contexts": FIN,
    },
    {
        "slug": "relatorio-mes", "sort_order": 32, "audience": "clinic",
        "title": "Como ver e imprimir o relatório do mês detalhado",
        "summary": "No Relatório do caixa há a opção de imprimir o mês com todas as entradas e saídas.",
        "keywords": "relatório, relatorio mensal, mês, imprimir, pdf, entradas e saídas, extrato, resumo do mês, relatório do caixa",
        "steps": "Abra Financeiro e depois Relatório do caixa.\n"
                 "Escolha o período e o profissional, se quiser, e clique em \"Aplicar filtros\".\n"
                 "Para o mês completo, abra \"Mês detalhado\".\n"
                 "Clique em \"Imprimir / PDF\" para imprimir ou salvar.",
        "tip": "", "url_name": "clinic-cash-report", "url_label": "Abrir o Relatório do caixa", "contexts": FIN,
    },
    {
        "slug": "quanto-cada-profissional", "sort_order": 34, "audience": "clinic",
        "title": "Como saber quanto foi para cada dentista no dia",
        "summary": "O Caixa do dia e a folha mostram o total por profissional e por forma de pagamento.",
        "keywords": "quanto recebeu, quanto ganhou, quanto cada dentista, total por profissional, repasse, Dr, produção do dentista, por profissional, fechamento por profissional",
        "steps": "Abra Financeiro e depois Caixa do dia.\n"
                 "Veja o quadro \"Quanto foi para cada profissional\".\n"
                 "Para os detalhes, abra a folha: \"Fechamento do dia por profissional e forma de pagamento\".",
        "tip": "No Relatório do caixa você filtra um profissional em um período maior.",
        "url_name": "clinic-cash-panel", "url_label": "Abrir o Caixa do dia", "contexts": FIN,
    },
    {
        "slug": "cadastrar-paciente", "sort_order": 40, "audience": "clinic",
        "title": "Como cadastrar um paciente novo",
        "summary": "Use \"Novo paciente\" na tela de Pacientes ou no Prontuário.",
        "keywords": "cadastrar paciente, novo paciente, cadastro, adicionar paciente, ficha, incluir paciente, cliente novo",
        "steps": "No menu, clique em Pacientes (ou Prontuário).\n"
                 "Clique em \"Novo paciente\".\n"
                 "Preencha nome, telefone (WhatsApp) e data de nascimento.\n"
                 "Salve o cadastro.",
        "tip": "Com a data de nascimento, o paciente recebe a mensagem automática de aniversário.",
        "url_name": "dental-patient-create", "url_label": "Cadastrar paciente", "contexts": "/app/odontologia/\n/app/pacientes",
    },
    {
        "slug": "agendar-consulta", "sort_order": 42, "audience": "all",
        "title": "Como marcar um horário na agenda",
        "summary": "Crie o agendamento pela Agenda ou pelo botão \"Agendar\" no cadastro do paciente.",
        "keywords": "agendar, marcar consulta, marcar horário, agendamento, nova consulta, agenda, horário, encaixe",
        "steps": "No menu, clique em Agenda.\n"
                 "Clique em \"+ Novo agendamento\".\n"
                 "Escolha o paciente, o profissional, o serviço, o dia e o horário.\n"
                 "Salve. O horário aparece na agenda e na recepção.",
        "tip": "No prontuário do paciente, o botão \"Agendar\" já abre com o paciente escolhido.",
        "url_name": "operation-calendar", "url_label": "Abrir a Agenda", "contexts": "/app/calendario/\n/app/recepcao/",
    },
    {
        "slug": "paciente-chegou", "sort_order": 44, "audience": "clinic",
        "title": "Como avisar que o paciente chegou",
        "summary": "Na Recepção ou nos Atendimentos do dia, clique em \"Paciente chegou\".",
        "keywords": "paciente chegou, chegada, check-in, sala de espera, recepção, confirmar presença, aguardando",
        "steps": "No menu, clique em Recepção.\n"
                 "Ache o paciente na lista do dia (ou use a busca).\n"
                 "Clique em \"Paciente chegou\".\n"
                 "O dentista vê o paciente como aguardando atendimento.",
        "tip": "", "url_name": "reception-panel", "url_label": "Abrir a Recepção", "contexts": "/app/recepcao/",
    },
    {
        "slug": "receber-no-prontuario", "sort_order": 46, "audience": "dental",
        "title": "Como receber o pagamento pelo prontuário do paciente",
        "summary": "No prontuário há a caixa \"Receber pagamento\", que lança direto no caixa de hoje.",
        "keywords": "receber prontuário, pagamento no prontuário, receber pagamento, cobrar paciente, prontuario",
        "steps": "Abra o Prontuário e escolha o paciente.\n"
                 "Desça até \"Receber pagamento\".\n"
                 "Escolha o profissional e preencha \"Dentista (R$)\" e \"Consultório (R$)\".\n"
                 "Escolha a forma de pagamento (ou duas formas) e confirme.\n"
                 "O valor entra no caixa de hoje ligado ao paciente.",
        "tip": "Pode lançar R$ 0 para avaliação ou reparo sem custo.",
        "url_name": "dental-assessments", "url_label": "Abrir o Prontuário", "contexts": "/app/odontologia/",
    },
    {
        "slug": "plano-tratamento", "sort_order": 48, "audience": "dental",
        "title": "Como montar o plano de tratamento",
        "summary": "No prontuário do paciente, adicione os procedimentos em \"Plano de tratamento\".",
        "keywords": "plano de tratamento, orçamento, procedimentos, tratamento, odontograma, executar procedimento",
        "steps": "Abra o Prontuário e escolha o paciente.\n"
                 "Vá até \"Plano de tratamento\" e adicione os procedimentos.\n"
                 "Clique em \"Salvar plano de tratamento\".\n"
                 "Quando fizer o procedimento, clique em \"Executar\": ele vai para a evolução.",
        "tip": "", "url_name": "dental-assessments", "url_label": "Abrir o Prontuário", "contexts": "/app/odontologia/",
    },
    {
        "slug": "evolucao-clinica", "sort_order": 50, "audience": "dental",
        "title": "Como registrar a evolução do atendimento",
        "summary": "Escreva a evolução no prontuário e finalize o atendimento.",
        "keywords": "evolução, evolucao, anotação, registrar atendimento, finalizar atendimento, prontuário, anotar",
        "steps": "Abra o Prontuário do paciente.\n"
                 "Em \"Evolução clínica\", escreva o que foi feito.\n"
                 "Clique em \"Salvar rascunho\" para continuar depois, ou em \"Salvar e finalizar atendimento\".\n"
                 "Para corrigir algo já finalizado, use \"Retificar lançamento\".",
        "tip": "", "url_name": "dental-assessments", "url_label": "Abrir o Prontuário", "contexts": "/app/odontologia/",
    },
    {
        "slug": "documentos", "sort_order": 52, "audience": "clinic",
        "title": "Como emitir atestado, receita ou outro documento",
        "summary": "No prontuário use \"Emitir documento\"; os modelos ficam em Documentos.",
        "keywords": "atestado, receita, documento, declaração, termo, imprimir documento, pdf, assinatura",
        "steps": "Abra o Prontuário do paciente.\n"
                 "Vá até \"Emitir documento\" e escolha o modelo.\n"
                 "Revise o texto e gere o documento.\n"
                 "Imprima ou salve em PDF.",
        "tip": "Os modelos podem ser ajustados em Documentos → Modelos.",
        "url_name": "clinical-documents", "url_label": "Abrir Documentos", "contexts": "/app/odontologia/\n/app/clinica/documentos/",
    },
    {
        "slug": "design-documentos", "sort_order": 53, "audience": "clinic", "managers_only": True,
        "title": "Como mudar o visual dos documentos (cabeçalho, rodapé e banners)",
        "summary": "O gestor escolhe cor, letra, cabeçalho e rodapé dos PDFs, e pode colocar banners de imagem.",
        "keywords": "design, layout, visual, timbre, papel timbrado, banner, cabeçalho, rodapé, logo, cor do documento, personalizar documento, atestado bonito",
        "steps": "Abra Documentos e clique em \"Design dos documentos\" (somente gestor).\n"
                 "Em Cabeçalho, escolha logo centralizada, logo à esquerda, só o nome ou \"Banner (imagem) no cabeçalho\" e envie a imagem.\n"
                 "Em Rodapé, escolha contatos e endereço ou um banner (com ou sem os contatos) e envie a imagem.\n"
                 "Ajuste a cor principal, a letra, as faixas coloridas e a logo de fundo.\n"
                 "Confira a prévia do PDF ao lado e clique em \"Salvar design\".",
        "tip": "Use imagens largas: cerca de 2480 × 400 px no cabeçalho e 2480 × 250 px no rodapé. Documentos já emitidos não mudam.",
        "url_name": "clinical-document-design", "url_label": "Abrir Design dos documentos", "contexts": "/app/clinica/documentos/",
    },
    {
        "slug": "inativar-paciente", "sort_order": 54, "audience": "clinic",
        "title": "Como inativar ou reativar um paciente",
        "summary": "No cadastro do paciente há o botão \"Inativar\"; inativos podem ser reativados.",
        "keywords": "inativar paciente, desativar, excluir paciente, apagar paciente, reativar, paciente inativo",
        "steps": "Abra o paciente pelo Prontuário ou por Pacientes.\n"
                 "Clique em \"Inativar\" e confirme.\n"
                 "Para voltar, abra o paciente inativo e clique em \"Reativar paciente\".",
        "tip": "Inativar não apaga o histórico clínico nem o financeiro.",
        "url_name": "dental-assessments", "url_label": "Abrir o Prontuário", "contexts": "/app/odontologia/",
    },
    {
        "slug": "aniversariantes", "sort_order": 60, "audience": "clinic",
        "title": "Como ver os aniversariantes e as mensagens automáticas",
        "summary": "O menu Aniversariantes mostra os pacientes do dia, quem já recebeu a mensagem e os horários programados.",
        "keywords": "aniversário, aniversariantes, parabéns, mensagem de aniversário, felicitação, aniversariante do dia",
        "steps": "No menu, clique em Aniversariantes.\n"
                 "Veja a lista de pacientes que fazem aniversário hoje.\n"
                 "A coluna de status mostra quem já recebeu a mensagem e o horário programado.\n"
                 "Use os botões do topo para conectar o WhatsApp ou personalizar a mensagem.",
        "tip": "Só recebem mensagem pacientes com data de nascimento e que aceitaram receber comunicações.",
        "url_name": "clinic-birthdays-today", "url_label": "Abrir Aniversariantes", "contexts": "/app/clinica/aniversariantes/",
    },
    {
        "slug": "mensagem-aniversario", "sort_order": 62, "audience": "clinic",
        "title": "Como personalizar a mensagem de aniversário",
        "summary": "Edite o texto e use variáveis como {nome}, {idade} e {empresa}.",
        "keywords": "personalizar mensagem, texto de aniversário, variáveis, nome do paciente, configurar aniversário, mensagem automática",
        "steps": "Abra Aniversariantes e clique no botão de personalizar a mensagem.\n"
                 "Escreva o texto. As variáveis disponíveis aparecem explicadas ao lado do campo.\n"
                 "Marque \"Ativar felicitações automáticas\", escolha o canal e a hora inicial do envio.\n"
                 "Clique em \"Salvar mensagem\".",
        "tip": "O gestor pode liberar essa tela para a recepção em Permissões da recepção.",
        "url_name": "clinic-birthday-settings", "url_label": "Personalizar mensagem", "contexts": "/app/clinica/aniversariantes/\n/app/clinica/financeiro/aniversarios/",
    },
    {
        "slug": "conectar-whatsapp", "sort_order": 64, "audience": "all",
        "title": "Como conectar o WhatsApp da clínica (QR Code)",
        "summary": "Leia o QR Code com o WhatsApp do celular da clínica.",
        "keywords": "whatsapp, conectar whatsapp, qr code, qrcode, ler qr, desconectou, zap, celular",
        "steps": "Abra a tela Conectar WhatsApp (pelo menu Aniversariantes ou Comunicação).\n"
                 "Clique em \"Conectar / atualizar QR\".\n"
                 "No celular, abra o WhatsApp → Aparelhos conectados → Conectar um aparelho.\n"
                 "Aponte a câmera para o QR Code da tela e aguarde aparecer \"Conectado\".",
        "tip": "Se o QR expirar, clique de novo em \"Conectar / atualizar QR\".",
        "url_name": "tenant-whatsapp-settings", "url_label": "Conectar WhatsApp", "contexts": "/app/comunicacao/\n/app/clinica/aniversariantes/",
    },
    {
        "slug": "permissoes-recepcao", "sort_order": 70, "audience": "clinic", "managers_only": True,
        "title": "Como liberar ou bloquear funções para a recepção",
        "summary": "O gestor escolhe o que a recepção pode fazer em Permissões da recepção.",
        "keywords": "permissões, permissao, recepção, liberar acesso, bloquear, recepcionista, acesso da recepção, secretária",
        "steps": "Entre como gestor e abra Financeiro.\n"
                 "Clique em Permissões da recepção.\n"
                 "Marque o que a recepção pode fazer (caixa, despesas, WhatsApp, aniversários...).\n"
                 "Clique em \"Salvar permissões\".",
        "tip": "", "url_name": "clinic-reception-permissions", "url_label": "Abrir Permissões", "contexts": FIN,
    },
    {
        "slug": "instalar-app", "sort_order": 90, "audience": "all",
        "title": "Como instalar o ApPlanner no celular ou no computador",
        "summary": "Use o aviso \"Baixe o app do ApPlanner\" ou o menu do navegador.",
        "keywords": "instalar, aplicativo, app, celular, atalho, tela inicial, baixar app, iphone, android",
        "steps": "Abra o ApPlanner no navegador do celular ou computador.\n"
                 "Clique em \"Baixar o app\" no aviso que aparece embaixo.\n"
                 "No iPhone: toque em Compartilhar → Adicionar à Tela de Início.\n"
                 "Abra pelo ícone novo, em tela cheia.",
        "tip": "", "url_name": "", "url_label": "", "contexts": "",
    },
]
