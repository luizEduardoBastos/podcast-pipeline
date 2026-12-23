# Por que a computação sem servidor mudou o jeito de criar sistemas

Durante muito tempo, colocar um sistema no ar significava alugar ou comprar servidores, instalar sistema operacional, aplicar atualizações de segurança e torcer para que a máquina aguentasse os picos de acesso. Uma parte grande do trabalho de uma equipe ia para manter essas máquinas funcionando, e não para o produto em si.

A computação sem servidor, ou serverless, inverte essa lógica. Em vez de manter uma máquina ligada o tempo todo, você escreve funções pequenas que rodam só quando algo acontece: um arquivo chega, alguém clica num botão, um horário é atingido. O provedor de nuvem cuida de ligar, escalar e desligar a infraestrutura.

Três consequências práticas se destacam. Primeiro, o custo acompanha o uso: se ninguém usa o sistema, a conta fica perto de zero. Segundo, a escala é automática: dez ou dez mil eventos são tratados sem que você precise prever a demanda. Terceiro, o sistema fica dividido em peças pequenas, o que facilita testar e trocar cada parte.

Também existem cuidados. Cada função tem limite de tempo de execução, o primeiro acesso depois de um período parado pode ser um pouco mais lento e é preciso pensar bem em como as peças conversam entre si, com filas e orquestradores como o Step Functions.

Este próprio episódio é um exemplo: a nota foi enviada a um bucket do S3, uma máquina de estados chamou o Bedrock para escrever o roteiro, o Polly gerou as vozes e o resultado foi publicado num feed de podcast, sem nenhum servidor ligado esperando.
