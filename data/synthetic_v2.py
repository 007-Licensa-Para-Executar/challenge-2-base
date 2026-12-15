"""Gerador offline determinístico do dataset sintético v2 (6 macrotemas).

Objetivos desta versão:
- Relatos clínicos curtos e longos (quebra o atalho comprimento→outros da v1).
- Relatos neutros curtos e longos para a classe `outros`.
- Diversidade de aberturas (sem intros globais compartilhadas entre classes).
- Sem integração Ollama; seed fixa; não altera `synthetic_diaries.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import random
import re
from pathlib import Path
from typing import Any

from data.taxonomy import CLASSES, SAFEGUARD_CLASS

logger = logging.getLogger(__name__)

DEFAULT_OUTPUT = Path("data/synthetic/synthetic_diaries_v2.json")
CLINICAL_CLASSES: tuple[str, ...] = tuple(c for c in CLASSES if c != SAFEGUARD_CLASS)

# Relatos clínicos curtos (~60–130 chars). Sem intro de desabafo compartilhada.
_SHORT_CLINICAL: dict[str, list[str]] = {
    "autopercepcao": [
        "Olhei no espelho e só vi inadequação; não aguentei ficar ali.",
        "Senti vergonha da minha voz na reunião e me calei o resto do dia.",
        "Me cobrei o dia inteiro por um erro pequeno e me achei incapaz.",
        "Comparei meu currículo com o dos colegas e me senti uma fraude.",
        "Não consigo me olhar sem achar que estou sempre atrasado na vida.",
        "A autocrítica veio forte depois do feedback; duvidei do meu valor.",
        "Me senti invisível e sem talento depois de mais uma recusa.",
        "Andei encolhido o dia todo, com vergonha da minha aparência.",
        "Qualquer elogio soou falso; só acredito quando me criticam.",
        "Saí da conversa convencido de que sou medíocre demais.",
        "Evitei fotos em grupo porque não gosto de como apareço.",
        "Passei a tarde me culpando por não ser 'bom o suficiente'.",
        "Tive vontade de sumir depois de me comparar nas redes.",
        "Não celebrei o acerto; só foquei no que ainda falta em mim.",
        "Me senti pequeno e frágil ao ouvir o sucesso de outra pessoa.",
        "A sensação de ser impostor voltou forte antes de dormir.",
        "Odeio como falo; pareço inseguro até para mim mesmo.",
        "Passei um dia inteiro achando que estrago tudo que toco.",
        "Não aguentei a imagem no espelho do elevador hoje.",
        "Fiquei paralisado pela ideia de que nunca vou melhorar.",
    ],
    "vinculos": [
        "Brigamos de novo e fiquei horas sem responder a mensagem.",
        "Senti ciúme bobinho e estraguei o clima do jantar.",
        "Minha mãe ligou cobrando visita e eu travei na culpa.",
        "O silêncio do meu parceiro depois da discussão doeu.",
        "Evitei o almoço em família para não ouvir cobranças.",
        "Uma amiga cancelou e interpretei como rejeição pessoal.",
        "Discuti com meu irmão sobre dinheiro e saí mal.",
        "Quis pedir desculpas, mas o orgulho travou a conversa.",
        "Senti distância no relacionamento sem saber como falar.",
        "Meu pai criticou minha escolha e eu fechei a cara.",
        "Fiquei magoado com um comentário 'de brincadeira' dela.",
        "Terminei a call com a família ainda com nó na garganta.",
        "A traição antiga voltou à cabeça sem eu querer.",
        "Sofri com a frieza dele depois da briga de ontem.",
        "Não aguentei mais mediar conflito entre parentes.",
        "Senti solidão mesmo com gente em casa.",
        "Uma mensagem seca do ex bagunçou meu fim de tarde.",
        "Cancelei o encontro porque temia outra discussão.",
        "Fiquei magoado por não terem me incluído no plano.",
        "A cobrança da sogra me deixou irritado e calado.",
    ],
    "desempenho": [
        "A meta da sprint me deixou tenso o dia inteiro.",
        "Travei na planilha e senti medo do prazo de amanhã.",
        "O chefe pediu urgência e meu estômago revirou.",
        "Estudei pouco para a prova e o pânico bateu.",
        "A reunião de alinhamento só aumentou minha pressão.",
        "Atrasei a entrega e passei a tarde me cobrando.",
        "Vi a nota baixa e pensei em desistir da matéria.",
        "O cliente reclamou e fiquei sem reação no chat.",
        "Contas apertadas; fiquei calculando o mês na cabeça.",
        "Procrastinei o relatório e agora o prazo esmaga.",
        "A fila de e-mails do trabalho não para de crescer.",
        "Fiquei travado no código e senti vergonha da equipe.",
        "A cobrança de produtividade tirou meu foco.",
        "A bolsa da faculdade depende dessa nota; estou tenso.",
        "Recebi feedback duro e não consegui voltar ao trabalho.",
        "O orçamento estourou e a ansiedade financeira voltou.",
        "Passei o domingo remoendo a apresentação de segunda.",
        "Não entreguei o que prometi e o medo da cobrança veio.",
        "A prova oral me deixou a voz falhando.",
        "O atraso no projeto virou cobrança em cadeia.",
    ],
    "fisico": [
        "Acordei com dor de cabeça e o corpo pesado.",
        "Dormi mal; o coração disparava sem motivo claro.",
        "A insônia voltou e já são três da manhã.",
        "Senti aperto no peito depois do café.",
        "A gastrite incomodou o dia todo no escritório.",
        "Cansei demais só de subir a escada.",
        "O sono fragmentado me deixou irritado e lento.",
        "Tive um pesadelo e acordei suando frio.",
        "A dor na nuca não passa desde ontem.",
        "Fiquei enjoado e sem apetite o dia inteiro.",
        "O remédio novo me deixou zonzo de manhã.",
        "Senti taquicardia na fila do banco.",
        "A fadiga bateu cedo e eu cancelei o treino.",
        "Dores no ombro atrapalharam até digitar.",
        "Não consegui pegar no sono antes das duas.",
        "A pressão emocional virou dor de estômago.",
        "Acordei engasgado de ansiedade física.",
        "O corpo travou de cansaço depois do plantão.",
        "A respiração curta voltou no meio da tarde.",
        "Passei a noite virando na cama sem descanso.",
    ],
    "rupturas": [
        "Lembrei do velório e a saudade apertou o peito.",
        "Vi uma foto antiga e chorei sem conseguir parar.",
        "A data da morte do meu pai me derrubou hoje.",
        "Senti o vazio da casa depois que ela partiu.",
        "Evitei a rua onde fazíamos o passeio juntos.",
        "A voz dele ainda ecoa na minha cabeça.",
        "Guardei a roupa dela e não aguentei o cheiro.",
        "O luto voltou forte sem aviso no almoço.",
        "Não consigo ouvir aquela música sem chorar.",
        "Senti raiva e tristeza misturadas pela perda.",
        "Falei com a tumba no silêncio do cemitério.",
        "Sonhei com ele e acordei com o peito aberto.",
        "A cadeira vazia na mesa ainda me dói.",
        "Evitei contar a notícia de novo para não chorar.",
        "A saudade veio em onda no meio do expediente.",
        "O aniversário dele sem ele foi insuportável.",
        "Achei um bilhete antigo e me desmontei.",
        "Não consigo doar as coisas; parece abandono.",
        "A ausência dele deixa tudo sem sentido hoje.",
        "Chorei no banheiro para ninguém me ver.",
    ],
}

# Relatos clínicos longos com aberturas distintas por classe (não globais).
_LONG_CLINICAL: dict[str, list[str]] = {
    "autopercepcao": [
        "Quando me vejo nas fotos do celular, só enxergo defeitos e a sensação de nunca ser suficiente. Compareço às reuniões com o corpo presente e a cabeça listando tudo o que fiz de errado. Até os elogios soam como cortesia e eu já saio planejando como me esconder melhor amanhã.",
        "Hoje a autocrítica falou mais alto que qualquer tarefa. Olhei o espelho do banheiro e pensei que meu rosto e minha postura denunciam fracasso. Guardei a camisa nova sem usar porque não mereço 'aparecer bem' e passei a tarde me diminuindo em silêncio.",
        "Sinto que caminho sempre atrás das outras pessoas da minha idade. Cada conquista alheia vira prova de que estou estagnado. Tentei escrever no diário algo gentil sobre mim e só saíram cobranças; parece que não sei gostar de quem eu sou.",
        "Depois do feedback, construí uma narrativa inteira de incapacidade. Repeti mentalmente que sou fraude, que enganei a equipe e que qualquer dia descobrem. Evitei olhar as pessoas nos olhos e saí mais cedo só para não confirmar a vergonha.",
        "A comparação nas redes me deixou oco. Cada história de promoção ou viagem reforça a ideia de que meu valor está abaixo do mínimo. Fiquei horas editando uma mensagem e apaguei tudo porque achei que minha opinião não importa.",
        "Não consigo celebrar um acerto sem imediatamente achar o próximo buraco. Hoje finalizei um trabalho decente e, em minutos, já estava me chamando de medíocre por detalhes mínimos. Essa voz interna não descansa e me deixa exausto de mim mesmo.",
        "Senti vergonha da minha aparência no espelho do elevador e desci um andar a mais só para evitar o encontro. É ridículo, mas a inadequação corporal toma conta rápido. Passei o restante do dia com a postura fechada e a certeza de que atrapalho o ambiente.",
        "A sensação de impostor voltou antes da apresentação. Ensaiei a fala e ainda assim imaginei todos percebendo que não sei o suficiente. No fim, falei baixo, me desculpei demais e saí convencido de que confirmei a incompetência.",
    ],
    "vinculos": [
        "A discussão com meu parceiro começou por um detalhe bobo e virou um silêncio longo. Cada notificação sem resposta aumenta a distância. Queria dizer que sinto falta de proximidade, mas o medo de outra briga me faz engolir as palavras.",
        "Minha mãe cobrou presença e eu reagi mal. Depois fiquei com culpa por ter respondido seco, sabendo que ela também está cansada. A dinâmica familiar parece um cabo de guerra em que ninguém consegue pedir ajuda sem magoar.",
        "Uma amiga cancelou o café e eu transformei isso em rejeição pessoal. Sei que pode ser só agenda, mas a interpretação imediata foi abandono. Passei a noite relendo a conversa e ensaiando cobranças que só piorariam o vínculo.",
        "O jantar em família virou palco de cobranças antigas. Meu irmão trouxe dinheiro, meu pai trouxe críticas, e eu saí sem conseguir defender um limite. Cheguei em casa com raiva e tristeza misturadas, sem saber como retomar o diálogo.",
        "Senti ciúme quando vi a mensagem no celular e estraguei o clima do fim de semana. Em vez de perguntar com calma, acusei. Agora temos dois problemas: a insegurança que eu trouxe e a ferida que causei na confiança.",
        "Depois do término, ainda trocamos mensagens práticas e cada uma reabre a ferida. Quero distância saudável, mas também temo o vazio. Hoje bloqueei, desbloqueei e terminei exausto de negociar um espaço que ainda não existe.",
        "Tentei mediar a briga entre parentes e saí como vilão dos dois lados. Carrego a sensação de que relacionamentos próximos exigem um preço emocional alto demais. No fim do dia, só queria silêncio e alguém que não cobrasse nada.",
        "A frieza depois da discussão doeu mais que a discussão. Dividimos a casa em rotinas paralelas, sem olhar. Queria reconectar, mas qualquer aproximação parece risco de nova explosão, então fico no meio-termo cansativo.",
    ],
    "desempenho": [
        "A sprint acabou virando uma corrida sem linha de chegada. Cada nova urgência empurra a anterior e eu já não sei o que é prioridade de verdade. Saí da reunião com o peito apertado, a lista maior e a certeza de que o prazo é irreal.",
        "Estudei a madrugada inteira e ainda assim abri a prova com a mente em branco. A pressão da nota, da bolsa e da expectativa em casa se misturam. Voltei para o quarto remoendo cada questão e calculando o estrago se eu for mal.",
        "O cliente reclamou em público no chat da equipe. Tentei explicar o atraso, mas a cobrança veio seca. Passei a tarde revisando entregas antigas com medo de outro estouro e sem conseguir concentrar no que ainda falta.",
        "As contas do mês não fecham e isso invade o trabalho. Fico calculando boletos no meio da planilha e perco o fio da tarefa. A vergonha financeira se junta à pressão de performance e vira um nó só.",
        "Procrastinei o relatório porque o medo de entregar errado travou a mão. Agora o prazo está em cima e a ansiedade é maior. Abro o arquivo, fecho, releio o e-mail do chefe e ainda não avancei o suficiente.",
        "A apresentação de amanhã já roubou o domingo. Ensaiei slides, mudei a ordem três vezes e ainda assim imagino perguntas que não sei responder. O corpo reage como se a cobrança já tivesse começado.",
        "Recebi um feedback duro sobre produtividade e interpretei como ameaça velada. Voltei para a mesa acelerado, respondendo e-mails sem qualidade só para parecer disponível. No fim, produzi ruído e mais medo de nova cobrança.",
        "A faculdade e o estágio estão competindo pelo mesmo sono. Entrego um lado e decepciono o outro. Hoje escolhi o prazo do trabalho e a matéria ficou para madrugada; sinto que qualquer escolha é perda.",
    ],
    "fisico": [
        "São quase três da manhã e o corpo não entrega sono. O peito acelera sem motivo claro, a mandíbula trava e qualquer barulho da rua vira alerta. Já tentei chá, celular longe e respiração; a noite continua ruidosa por dentro.",
        "A dor de cabeça começou na nuca e desceu para os ombros no meio do expediente. Remédio fraco, luz do monitor e a sensação de estômago revirado. Saí mais cedo porque o corpo pediu pausa antes da mente aceitar.",
        "Acordei de um pesadelo suando e levei horas para baixar a respiração. Durante o dia a fadiga ficou grudada, como se eu tivesse corrido sem sair do lugar. Até o almoço leve pesou e a vontade era só deitar.",
        "A gastrite voltou depois do café. Queimação, enjoo e a irritação de quem precisa render com o corpo em alerta. Evitei a reunião presencial porque temia precisar sair no meio; isso só aumentou a tensão.",
        "Senti taquicardia na fila e precisei me apoiar. Não era esforço físico, era o corpo respondendo a cobrança acumulada. Cheguei em casa e ainda assim não relaxei; o coração parecia lembrar do aperto.",
        "Dormi em blocos de quarenta minutos e acordei pior. A concentração não segura uma página. Cansei de tarefas simples e a dor muscular aparece sem treino; é exaustão pura.",
        "O remédio novo me deixou zonzo e a boca seca. Mesmo assim tentei cumprir a rotina e só piorou a náusea. Anotei os sintomas para a consulta, com medo de parecer exagero e com medo de ignorar algo sério.",
        "A respiração curta voltou no fim da tarde. Abri a janela, sentei e contei respirações até o tremor passar. Não foi uma crise longa, mas o corpo ficou em modo de alerta até de noite.",
    ],
    "rupturas": [
        "A data da morte chegou sem eu precisar olhar o calendário. O corpo lembrou primeiro: peito apertado, vontade de chorar no banheiro do trabalho. Guardei a foto na gaveta e mesmo assim a ausência ocupou a sala inteira.",
        "Passei na rua onde andávamos juntos e precisei atravessar. Cada vitrine familiar virou lembrança. Cheguei em casa e fiquei olhando a cadeira vazia como se ela ainda pudesse responder.",
        "Sonhei com a voz dele e acordei chamando o nome. A saudade não veio suave; veio como onda. Tentei escrever uma carta que ninguém vai ler e parei no meio porque a letra tremeu demais.",
        "No cemitério fiquei em silêncio mais tempo do que planejei. Falar em voz alta parecia estranho e necessário. Voltei no ônibus com o cheiro da flor ainda nas mãos e a certeza de que o luto não tem atalho.",
        "Achei um bilhete antigo dentro de um livro e o dia desandou. Ri do trecho engraçado e chorei em seguida. Guardei de novo entre as páginas, incapaz de jogar fora e incapaz de ler até o fim.",
        "As pessoas pedem para eu 'seguir em frente' como se existisse um botão. Eu só consigo atravessar horas. Hoje a saudade misturou raiva e ternura; odiei a ausência e amei a memória ao mesmo tempo.",
        "Evitei a música que tocava no velório e ela apareceu num alto-falante da rua. Precisei entrar numa loja qualquer só para respirar. A perda continua encontrando caminhos novos para me achar.",
        "Separei roupas para doação e não consegui fechar a sacola. Cada tecido carrega cheiro e história. Adiei a decisão mais uma vez, com culpa por guardar e culpa por imaginar largar.",
    ],
}

# Neutros curtos limpos (sem negação de sintoma clínico).
_SHORT_OUTROS: list[str] = [
    "Comprei pão na padaria e voltei andando pela sombra.",
    "Organizei a gaveta de cabos e etiquetei os carregadores.",
    "Reguei as plantas da varanda depois do almoço.",
    "Assisti a um episódio curto de culinária no fim da tarde.",
    "Limpei a mesa e deixei o caderno pronto para amanhã.",
    "Passei na feira e escolhi bananas e tomates maduros.",
    "Troquei a capa do travesseiro e abri a janela do quarto.",
    "Li dez páginas de um romance policial no sofá.",
    "Lavei a louça do jantar enquanto ouvia rádio.",
    "Caminhei até o correio para postar uma encomenda.",
    "Separei roupas para a lavagem da semana.",
    "Calibrei os pneus da bicicleta no pátio.",
    "Fiz um chá de camomila e anotei a lista do mercado.",
    "Arrumei os livros da prateleira por tamanho.",
    "Varri a entrada e sacudi o tapete da porta.",
    "Atualizei o calendário da geladeira com os compromissos.",
    "Testei a caneta nova no bloco de anotações.",
    "Ouvi um podcast de história no caminho do mercado.",
    "Dobrei as toalhas e guardei no armário do banheiro.",
    "Fotografei o pôr do sol da sacada sem filtro.",
    "Preparei um omelete simples com queijo e ervas.",
    "Troquei a lâmpada do corredor que piscava.",
    "Limpei o teclado e organizei a mesa de estudo.",
    "Levei o lixo reciclável até o container do prédio.",
    "Escolhi um filme leve para assistir depois do jantar.",
    "Ajustei o horário do despertador para a rotina da semana.",
    "Comprei ração e brinquei cinco minutos com o cachorro.",
    "Passei pano na varanda depois da chuva rápida.",
    "Imprimi duas páginas e grampiei o material da aula.",
    "Fiz alongamento curto perto da janela aberta.",
    "Anotei ideias de decoração num caderno pequeno.",
    "Reorganizei as xícaras na prateleira da cozinha.",
    "Peguei um livro na biblioteca e renovei o empréstimo.",
    "Lavei o copo térmico e preparei café para a garrafa.",
    "Observei os pássaros no fio da rua por alguns minutos.",
    "Costurei o botão da camisa azul com linha da cor.",
    "Desembaraçei os fios dos fones e guardei no estojo.",
    "Escrevi um cartão curto de agradecimento para enviar.",
    "Conferi a previsão do tempo e separei o guarda-chuva.",
        "Montei a lista de compras em ordem de corredor.",
]

# Neutros longos (rotina elaborada, sem léxico clínico).
_LONG_OUTROS: list[str] = [
    "Acordei no horário usual, abri as cortinas e preparei café coado enquanto a torrada dourava. Depois organizei a mochila com a agenda da semana, separei as chaves e saí caminhando até a padaria da esquina para comprar pão francês ainda quente.",
    "Passei a manhã reorganizando a estante: tirei o pó dos livros, alinhei as lombadas e separei três volumes para doar. No intervalo, reguei as samambaias da varanda e anotei num papel quais vasos precisavam de terra nova no fim de semana.",
    "Fui ao mercado com uma lista curta e voltei com frutas, arroz e café. Em casa, guardei tudo por categoria, limpei a gaveta de talheres e preparei uma sopa simples de legumes para o jantar, deixando a cozinha limpa antes de sentar no sofá.",
    "À tarde lavei a bicicleta no pátio, lubrifiquei a corrente e conferi os freios. Depois dei uma volta curta pelo quarteirão só para testar, cumprimentei o porteiro e guardei o capacete no suporte da entrada ao voltar.",
    "Separei as contas pagas numa pasta, atualizei a planilha simples de gastos domésticos e arquivei as notas fiscais da semana. Em seguida troquei as pilhas do controle remoto e li um capítulo de um livro de não ficção na poltrona.",
    "Aproveitei o tempo nublado para cozinhar feijão e congelar porções em potes pequenos. Enquanto esperava o fogo baixo, ouvi um programa de rádio sobre jardinagem e anotei duas dicas para as mudas da janela.",
    "Fui à biblioteca municipal devolver um romance e peguei uma biografia que estava na lista de espera. Caminhei de volta pela praça, sentei dez minutos no banco observando o movimento e cheguei em casa sem pressa para preparar o chá.",
    "Limpei o filtro do ar-condicionado, passei pano nas prateleiras da geladeira e reorganizei os potes da despensa por validade. Terminei a tarefa colocando música instrumental baixa e abrindo as janelas para ventilar o apartamento.",
    "No fim de semana montei uma prateleira pequena no escritório, guardei as ferramentas na caixa e etiquetei as gavetas. Depois preparei um suco de laranja, limpei a bancada e deixei a lista de compras pronta na porta da geladeira.",
    "Assisti a um documentário curto sobre astronomia, anotei os nomes de duas constelações e saí para a sacada olhar o céu limpo. Voltei, organizei a mesa, desliguei as luzes extras e preparei a roupa do dia seguinte com calma.",
    "Levei o carro ao posto só para calibrar os pneus e completar a água do limpador. No caminho de volta passei na papelaria por canetas e caderno, conversei dois minutos com o atendente sobre o tempo e cheguei a tempo de almoçar em casa.",
    "Passei a tarde dobrando roupa limpa, separando o que vai para doação e alinhando os cabides por cor. Em seguida limpei o espelho do corredor, troquei a capa da almofada da sala e sentei para ler o jornal impresso de domingo.",
    "Fui à feira cedo, escolhi cheiro-verde, bananas e batatas, e voltei carregando as sacolas com cuidado. Em casa lavei os legumes, preparei um caldo simples e deixei sobrar para o almoço do dia seguinte em uma panela tampada.",
    "Reorganizei os arquivos do computador em pastas por ano, apaguei downloads antigos e atualizei o backup externo. Depois limpei a tela, alinhei o teclado e coloquei um vaso pequeno de suculenta ao lado do monitor.",
    "Caminhei trinta minutos na ciclovia do bairro observando as árvores e voltei pelo mercado só para comprar pão de forma. Em casa tomei água, estendi a toalha na varanda e anotei no caderno o que preciso resolver na segunda-feira.",
    "Preparei uma receita nova de bolo de cenoura, medi os ingredientes com calma e limpei a forma enquanto esperava o forno esquentar. O cheiro tomou a cozinha; depois de assar, deixei esfriar na grade e guardei duas fatias para o lanche.",
    "Passei no horto, escolhi um vaso de alecrim e comprei terra adubada. Em casa replantei com cuidado, reguei pouco e coloquei o vaso na luz indireta da janela da cozinha, limpando a sujeira da bancada em seguida.",
    "Ouvi um disco inteiro de jazz enquanto passava o aspirador na sala e no corredor. Terminei abrindo as janelas, trocando a água do bebedouro do cachorro e sentando um pouco no sofá só para ouvir a faixa final com atenção.",
    "Fui ao correio, enfrentei uma fila curta e enviei a encomenda com seguro simples. No regresso comprei uma revista de história na banca, li duas páginas no ponto de ônibus e cheguei a tempo de preparar um chá antes do anoitecer.",
    "Organizei a caixa de ferramentas, separei parafusos por tamanho e consertei a dobradiça frouxa do armário. Depois lavei as mãos, preparei um café curto e anotei numa etiqueta a data da manutenção para não esquecer.",
    "Passei a manhã na lavanderia do prédio: separei cores, medi o sabão e dobrei tudo ainda morno. Enquanto a máquina trabalhava, respondia só mensagens práticas do condomínio e planejava o cardápio leve da semana num papel.",
    "No parque observei os patos no lago, caminhei a pista interna duas voltas e voltei antes do movimento crescer. Em casa lavei a garrafa d'água, limpei o tênis na entrada e deixei a mochila pronta perto da porta.",
    "Atualizei a lista de filmes para o mês, reservei um título na plataforma e preparei pipoca simples. Antes de começar, apaguei as luzes fortes, limpei a mesa de centro e silenciaram as notificações do celular por uma hora.",
    "Separei as correspondências da semana, rasguei os panfletos e arquivei o que importava. Em seguida limpei a caixa de entrada promocional do e-mail, marquei duas mensagens para responder amanhã e desliguei o computador cedo.",
        "Fiz um inventário rápido da despensa, anotei o que falta e montei a lista em ordem de corredor do mercado. Depois passei um pano na porta dos armários e organizei os potes de mantimentos com etiquetas novas.",
    "A tarde ficou para manutenção leve: troquei a lâmpada do corredor, testei as tomadas com uma luminária e limpei o espelho do banheiro. Terminei a tarefa ouvindo um programa de entrevistas e preparando água com gás e limão.",
    "Levei o cachorro para um passeio curto, observei as nuvens baixas e cumprimentei dois vizinhos na calçada. Em casa escovei o pelo dele no quintal, troquei a água do pote e limpei as patas na entrada.",
    "Cozinhei arroz, refoguei legumes e preparei uma salada simples para a semana. Dividi em marmitas, rotulei as datas e limpei o fogão. No fim, sentei na mesa só para revisar a lista de tarefas domésticas restantes.",
    "Passei na floricultura, escolhi sementes de girassol e um regador pequeno. Em casa preparei os vasos da varanda, misturei a terra e deixei tudo alinhado. Depois lavei as mãos e anotei o dia da primeira rega no calendário.",
    "Reorganizei a gaveta de meias e camisetas, descartei o que estava gasto e alinhei o que ficou. Ouvi um podcast de culinária enquanto trabalhava e terminei a tarefa preparando um café curto na cafeteira limpa.",
    "Fui de metrô fora do pico, li crônicas no caminho e desci uma estação antes só para caminhar o restante. Cheguei com folga, comprei fruta na esquina e preparei o lanche da tarde sem pressa na cozinha iluminada.",
    "Limpei o quintal, juntei folhas secas e organizei as cadeiras perto da parede. A brisa estava boa, então deixei a roupa no varal mais tempo e aproveitei para observar o céu antes de guardar as ferramentas.",
        "Montei um quebra-cabeça pequeno na mesa de jantar durante a tarde nublada. Sem compromisso de terminar rápido, só encaixando bordas e ouvindo música baixa. No intervalo preparei um chá e limpei as migalhas da toalha.",
    "Passei o pano no piso da varanda depois da chuva, coloquei os chinelos para secar e abri as janelas da sala. Em seguida organizei as revistas numa pilha e deixei um vaso com água limpa para as flores cortadas.",
    "Comprei papel sulfite e canetas na papelaria, voltei caminhando e separei o material na mesa. Imprimi um cronograma simples da semana, grampiei as folhas e guardei uma cópia na pasta da entrada.",
    "Assisti a um tutorial curto sobre poda de temperos e pratiquei no vaso de manjericão. Limpei as folhas secas, reguei pouco e lavei a tesoura. O cheiro ficou na cozinha enquanto eu preparava o jantar leve.",
    "Organizei os cabos da escrivaninha com abraçadeiras, etiquetei os carregadores e limpei a poeira atrás do monitor. Depois alinhei a cadeira, abri a janela e deixei a mesa pronta para o trabalho do dia seguinte.",
    "Fui ao horto municipal só para olhar as mudas e anotar nomes. Voltei com um saquinho de terra e uma pá pequena, replantei uma muda frágil e limpei a sujeira da entrada com o capacho molhado.",
    "Preparei um caldo verde seguindo uma receita de caderno antigo, medi os temperos com calma e deixei ferver baixo. Enquanto isso, limpei a pia, organizei as panelas e separei pratos para servir mais tarde.",
    "No fim do dia caminhei até a banca, comprei uma revista de arquitetura e voltei pela rua arborizada. Em casa preparei chá, li as primeiras páginas na poltrona e marquei duas ideias de organização para o quarto.",
]


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _family_id(text: str) -> str:
    canonical = _normalize_text(text)
    return "template_v2_" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]


def _take_unique(rng: random.Random, pool: list[str], count: int, used: set[str]) -> list[str]:
    """Amostra textos ainda não usados; se o pool acabar, permite reamostragem controlada."""
    available = [t for t in pool if _normalize_text(t) not in used]
    rng.shuffle(available)
    chosen: list[str] = []
    for text in available:
        if len(chosen) >= count:
            break
        chosen.append(text)
        used.add(_normalize_text(text))
    if len(chosen) < count:
        # fallback determinístico: variações mínimas por sufixo de contexto doméstico
        extras = [
            " Anotei isso no caderno antes de dormir.",
            " Registrei o dia com calma no fim da noite.",
            " Deixei essa nota curta para não esquecer.",
        ]
        base_cycle = list(pool)
        rng.shuffle(base_cycle)
        i = 0
        while len(chosen) < count and base_cycle:
            base = base_cycle[i % len(base_cycle)]
            candidate = (base + extras[i % len(extras)]).strip()
            key = _normalize_text(candidate)
            i += 1
            if key in used:
                continue
            used.add(key)
            chosen.append(candidate)
    return chosen


def generate_synthetic_dataset_v2(
    output_path: str | Path = DEFAULT_OUTPUT,
    short_per_clinical: int = 20,
    long_per_clinical: int = 20,
    short_outros: int = 40,
    long_outros: int = 40,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Gera `synthetic_diaries_v2.json` offline, determinístico e sem Ollama."""
    rng = random.Random(seed)
    used: set[str] = set()
    rows: list[dict[str, Any]] = []

    for cls in CLINICAL_CLASSES:
        shorts = _take_unique(rng, _SHORT_CLINICAL[cls], short_per_clinical, used)
        longs = _take_unique(rng, _LONG_CLINICAL[cls], long_per_clinical, used)
        for length_bin, texts in (("short", shorts), ("long", longs)):
            for text in texts:
                fam = _family_id(text)
                idx = sum(1 for r in rows if r["macro_tema"] == cls) + 1
                rows.append(
                    {
                        "id": f"syn_v2_{cls}_{idx:03d}",
                        "persona_id": "persona_v2_offline",
                        "macro_tema": cls,
                        "texto": text,
                        "modalidade": "texto",
                        "group_id": fam,
                        "template_id": fam,
                        "length_bin": length_bin,
                        "char_count": len(text),
                        "label_origin": "synthetic_v2_requested_class_unreviewed",
                        "generation_method": "offline_template_v2",
                        "taxonomia": "v6",
                        "dataset_version": "theme_v2",
                    }
                )

    short_o = _take_unique(rng, _SHORT_OUTROS, short_outros, used)
    long_o = _take_unique(rng, _LONG_OUTROS, long_outros, used)
    for length_bin, texts in (("short", short_o), ("long", long_o)):
        for text in texts:
            fam = _family_id(text)
            idx = sum(1 for r in rows if r["macro_tema"] == SAFEGUARD_CLASS) + 1
            rows.append(
                {
                    "id": f"syn_v2_{SAFEGUARD_CLASS}_{idx:03d}",
                    "persona_id": "persona_v2_offline",
                    "macro_tema": SAFEGUARD_CLASS,
                    "texto": text,
                    "modalidade": "texto",
                    "group_id": fam,
                    "template_id": fam,
                    "length_bin": length_bin,
                    "char_count": len(text),
                    "label_origin": "synthetic_v2_requested_class_unreviewed",
                    "generation_method": "offline_template_v2",
                    "taxonomia": "v6",
                    "dataset_version": "theme_v2",
                }
            )

    rng.shuffle(rows)
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Dataset sintético v2 salvo em %s (%d registros).", path, len(rows))
    return rows


def length_overlap_report(rows: list[dict[str, Any]], short_max: int = 150) -> dict[str, Any]:
    """Resumo de sobreposição de comprimento por classe (para asserts da preparação)."""
    by_class: dict[str, list[int]] = {c: [] for c in CLASSES}
    for row in rows:
        by_class[row["macro_tema"]].append(len(row["texto"]))
    report: dict[str, Any] = {}
    for cls, lengths in by_class.items():
        if not lengths:
            report[cls] = {"n": 0}
            continue
        short_n = sum(1 for n in lengths if n < short_max)
        report[cls] = {
            "n": len(lengths),
            "mean": round(sum(lengths) / len(lengths), 1),
            "min": min(lengths),
            "max": max(lengths),
            "short_lt": short_max,
            "short_count": short_n,
            "short_share": round(short_n / len(lengths), 3),
            "long_share": round(1 - short_n / len(lengths), 3),
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Gerador offline do dataset sintético v2")
    parser.add_argument("--output", "-o", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--short-per-clinical", type=int, default=20)
    parser.add_argument("--long-per-clinical", type=int, default=20)
    parser.add_argument("--short-outros", type=int, default=40)
    parser.add_argument("--long-outros", type=int, default=40)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    rows = generate_synthetic_dataset_v2(
        output_path=args.output,
        short_per_clinical=args.short_per_clinical,
        long_per_clinical=args.long_per_clinical,
        short_outros=args.short_outros,
        long_outros=args.long_outros,
        seed=args.seed,
    )
    report = length_overlap_report(rows)
    print(json.dumps({"n": len(rows), "length_by_class": report}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
