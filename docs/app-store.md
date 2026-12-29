# App Store vazia no S21 Ultra

O sintoma no SM-G998B é uma loja que abre sem conteúdo. Para testar, separe a
busca pública, a abertura de uma ficha no aplicativo e a ação de obter um app.
Só a última etapa pode produzir evidência de download ou instalação.

## Teste no kit que já está em uso

1. Confira a data e a hora do aparelho e abra um site conhecido no Safari.
2. Sem iniciar sessão, abra a [capa da loja brasileira](https://apps.apple.com/br/iphone)
   e a [ficha do VLC](https://apps.apple.com/br/app/id650377962). Para cada uma,
   registre se o iOS ficou no Safari ou mudou para a App Store e o que apareceu.
3. Abra a App Store pelo ícone e procure VLC na aba Buscar. Registre se a tela
   fica em branco, mostra uma animação de carregamento ou exibe uma mensagem.
   Se a ficha já apareceu no app, registre se o botão Obter também apareceu.

### Comparação opcional pela API pública

A página [tools/store-catalog/index.html](../tools/store-catalog/index.html)
consulta a [Search API da Apple](https://performance-partners.apple.com/search-api)
diretamente no navegador. O computador entrega apenas o HTML. Em uma rede local
de confiança, execute na raiz do repositório, substituindo o endereço de exemplo
pelo IP local do computador.

```sh
python3 -m http.server 8067 --bind 192.168.1.10 --directory tools/store-catalog
```

No Safari do S21, abra `http://192.168.1.10:8067/` com o mesmo IP, toque em
**Buscar** e teste VLC e Firefox. Encerre o servidor com Ctrl+C. Não sirva
a raiz do repositório. O arquivo também funciona aberto em um navegador que
execute JavaScript local. A visualização de arquivos do GitHub mostra o código.

A consulta sai só ao tocar no botão. O termo vai para `itunes.apple.com`.
O retorno da consulta entre domínios roda em um iframe isolado. Os links são
montados com o identificador numérico em `apps.apple.com/br/app/`. A página
compara o mínimo de iOS publicado com 16.7.16. Ela não verifica a CPU, recursos
de hardware, a disponibilidade de builds antigas ou a elegibilidade da conta.

| Observação | O que verificar em seguida |
| --- | --- |
| Sites normais também falham | Relógio, conexão Wi-Fi e [orientações de conectividade da Apple](https://support.apple.com/pt-br/108093). |
| Só a consulta da API falhou | Testar os dois links diretos. O navegador ou a rede pode bloquear o callback. |
| A busca pública responde, o app fica vazio | Comparar a ficha aberta por link com a aba Buscar dentro do app. A API pública usa um caminho diferente. |
| A ficha abre no app e a capa fica vazia | Investigar o carregamento da capa. A ficha já demonstra que o app consegue exibir parte do catálogo. |
| A ficha abre e Obter falha | Registrar a etapa e o texto do erro. Tratar login, download, instalação e primeira abertura separadamente. |

## Comparação com outros ports (29/12/2026)

| Projeto / fonte primária | Resultado verificável |
| --- | --- |
| [iDroid #804](https://github.com/tiann/iDroid/issues/804), [PR #1192](https://github.com/tiann/iDroid/pull/1192) | O preparo removia jobs da loja. Mantê-los sob demanda corrigiu as buscas XPC ausentes e permitiu renderizar a aba Hoje em um teste. O conteúdo ainda parava de carregar. A correção entrou em 13/12. |
| [iDroid #859](https://github.com/tiann/iDroid/issues/859) | Após essa correção, ainda houve relatos de “Cannot connect” com Safari funcionando (0.7.1 e 0.8). |
| [iDroid #210](https://github.com/tiann/iDroid/issues/210) | O teste no guest diferenciou falha persistente de getaddrinfo, requisições NSURLSession bem-sucedidas e reachability intermitente. A arquitetura de rede do iDroid é diferente da nossa. |
| [iDroid #5284](https://github.com/tiann/iDroid/issues/5284) | Um participante relatou busca e instalação concluída e abertura após reinício, em ambiente modificado por extensão externa. O mantenedor não demonstrou que isso funciona na instalação padrão. Não é uma correção XNU transplantável. |
| [Scion / Galaxy S9](https://scion-project.github.io/) | Declara que App Store e Apple ID não fazem parte do port. |
| [ios-sweet](https://github.com/dipa-studio/ios-sweet) | README declara que a imagem original tem apenas os apps de sistema. |
| [Galaxy XCover 5](https://hackios.appaiproxy.com/device/xcover-5) | O registro público não demonstra catálogo completo. |
| [Galaxy S20](https://www.reddit.com/r/hackios/comments/1xwpj31/ios_165_on_android_galaxy_s20_working/) | Autor relata vários recursos funcionais. Não há demonstração pública verificável de catálogo completo e instalação normal da loja neste post. |

Nenhuma dessas referências demonstra, de forma independente e reproduzível,
todo o catálogo nativo com o iOS 16.7.16 em hardware equivalente ao S21 Ultra.
O caso mais útil é o #804 porque identifica uma falha concreta de configuração
antes da camada de download. Não copiar alterações de autenticação, licenciamento
ou identidade de aparelho de outros projetos.

### Contraprova no S21, sem alterar o sistema

No código desta branch e no ramo recente de kits, `tools/s21-root-fixes.py`
não lista amsaccountsd, appstored, itunesstored ou jetpackassetd em REMOVE.
Outras dependências já foram excluídas para evitar ciclos de falhas no passado.
Isso não prova que os quatro jobs estejam presentes no cache efetivo do telefone.
A partir do cache atual (uma cópia local de System/Library/xpc/launchd.plist),
compare com outra cópia da imagem original do mesmo build 20H392, se disponível.

```sh
python3 tools/s21_store_jobs.py /caminho/privado/launchd-atual.plist \
  --baseline /caminho/privado/launchd-original.plist
```

`--baseline` é opcional. Se já houver cópias locais de plists de jobs
desabilitados, passe `--disabled arquivo.plist` para cada uma. A ferramenta
só lê arquivos e imprime estados dos rótulos selecionados, contagens de
MachServices e diferenças de presença. Não grava nada nem carrega jobs.
Uma declaração presente não demonstra que o serviço responde. Um override
ausente ou não fornecido é desconhecido, e uma diferença em relação ao original
não é autorização para reativar um serviço. Não publique os plists brutos.

O próximo teste é reproduzir o problema dentro de uma aplicação própria,
com consultas a um host público por getaddrinfo e NSURLSession, mantendo a
validação TLS normal. Compare com a abertura da ficha via Safari e a busca da
App Store, para separar DNS, reachability, serviço indisponível e renderização.

## Teste nativo de rede separado do kernel

O código próprio `tools/store-netprobe/storeprobe.m` usa APIs públicas de
Foundation, SystemConfiguration e libc. Compila para arm64 / iOS 16.0+
pelo fluxo [S21 native network probe](../.github/workflows/store-netprobe.yml),
sem KDK e sem recompilar o kernel. O artefato, quando o build tiver êxito,
contém o executável e o SHA-256. A assinatura ad hoc usada no laboratório
não é uma autorização para instalar ou executar em aparelhos que a recusem.
Não há serviço automático ou alteração de imagem/root. Execute somente com
um meio autorizado já disponível no userland do iOS; não rode no Android,
pois o resultado mediria outra pilha. Se o port ainda não tiver um meio
autorizado de iniciar esse binário, mantenha a etapa pendente.

Na sessão de teste, execute o binário próprio manualmente e guarde sua saída.
O envio à rede só acontece durante essa execução. Cada alvo tem três
medições limitadas em tempo: resolução libc (8 s), flags da rota (3 s) e
HTTPS (15 s de espera), em sequência. Três alvos permitem separar um
controle público, a ficha pública e a API de pesquisa sem login. O primeiro
e o segundo usam HEAD; uma resposta 3xx/4xx já pode indicar comunicação,
mas não conteúdo válido. A pesquisa recupera até 64 KiB, rejeita excesso
e reporta somente a contagem JSON, sem salvar ou exibir o corpo.
A sessão é efêmera e não segue redirecionamentos. A validação TLS continua
normal. Nenhum IP, URL, cookie, credencial ou conteúdo é gravado pelo probe.

```sh
# No iOS, apenas se já houver um caminho autorizado para executar o binário:
./storeprobe > storeprobe.txt
# No computador:
python3 tools/s21_net_report.py storeprobe.txt
```

| Resultado | Interpretação |
| --- | --- |
| DNS libc falha e HTTPS responde | Os caminhos de DNS divergem, como no relato iDroid #210. |
| Erro TLS | Investigar relógio e cadeia de confiança legítima; não desativar validação. |
| API pública retorna resultados | A pilha desse processo consegue consultar o catálogo público; investigar serviços nativos, IPC e apresentação. |
| Falha em todos os alvos | Priorizar rede/rota/DNS antes de atribuir à loja. |

## Resultado do log 157 (29/12/2026)

O proprietário confirmou que a ficha aberta pelo Safari apresentou uma
janela da loja vazia. A interface remota é acionada, mas o conteúdo ainda não
aparece. O registro contém atividade de StoreKitUIService e ProductPageExtension,
atividade do nome curto appstorecomponen e de amsengagementd, e um SIGKILL da
extensão (namespace 2, código 9, sem exceção registrada). A mesma saída aparece
duas vezes por replay. O namespace 2 é de sinal no XNU; não identifica o
emissor, nem permite concluir jetsam, falha de assinatura ou crash interno.
Também há dez recusas distintas do scaler do Safari em BGRA → 422f; não há
prova de que pertençam à ficha. O Wi-Fi associou, sem prova de DNS/TLS.
Não há registro S21STORE1/2 neste boot.

A próxima coleta separa a interface remota do AppStore principal. Faça o
teste da ficha direta e da loja nativa em boots separados, com a janela
aberta durante dois intervalos. Se a janela fechar antes, registre o
resultado visual e volte pela recuperação normal para guardar os totais.
Não alterar a política de encerramento de processos com base nesse SIGKILL.

O diagnóstico adicional `S21STOREK` conta apenas solicitações diretas de
`kill(2)` com PID positivo e SIGKILL/SIGTERM para ProductPageExtension, depois
da decisão existente de permissão e antes do envio do sinal. Preserva a
decisão e o envio originais. Os totais de recuperação têm categorias de
emissor fixas (runningboard, launchd, springboard, backboard, other).
Sem registro de PID ou nome arbitrário, sem mudança no tratamento de sinais.
Uma contagem positiva não demonstra que aquele sinal causou a saída;
contagens zero não excluem sinais do kernel, grupo de processos ou outras
APIs. O log 158 é do Calor 4 e ainda não contém este diagnóstico.

## Coleta opcional do XNU

O patch `0145-s21-store-catalog.patch` usa os arquivos C gerados pelos scripts
0111 e 0141 antes da aplicação dos patches. A numeração fica disponível nas
árvores testadas. O script 0145 do scaler é independente e permanece intacto.
Para testar em outro ramo, use a versão atual do patch e da ferramenta de
leitura desta PR (S21STORE2, compatível na leitura com S21STORE1). Preserve o kernel, os drivers e os argumentos
do kit atual como base. Não substitua um kit recente pela imagem antiga da main.

A opção vem desligada. Numa compilação de teste desse patch, inclua
`s21store=1` na linha de boot. O amostrador `sweetcputop` precisa estar ativo
e usa 20 segundos por padrão. Não é preciso aumentar a frequência.

- No início do boot, espere pelo menos um intervalo com a rede conectada e
  a App Store fechada. Abra a loja pelo ícone e aguarde dois intervalos.
- Para isolar a tentativa nativa, faça o teste do Safari em outro boot.
  Volte pela recuperação normal do kit para guardar a leitura final em pmsg.
- Use o log de **um** boot e guarde o arquivo bruto em local privado.
  Para voltar ao comportamento normal, retire `s21store=1`.

```sh
python3 tools/s21_store_report.py /caminho/privado/xnu-log.txt
```

Em kits anteriores, o leitor reconhece atividade da App Store no monitor de
CPU e conversões de imagem concluídas ou com falha. Remove repetições de
uma mesma transferência e não atribui uma imagem ao catálogo.

### Como interpretar S21STORE2 (e logs S21STORE1 anteriores)

| Grupo | Processos considerados |
| --- | --- |
| ui | AppStore |
| service | appstored, itunesstored, storekitd, amsaccountsd, jetpackassetd (os dois últimos desde v2) |
| media | amsengagementd |
| shared | nsurlsessiond, compartilhado entre apps |
| install | installd e, na varredura de processos, installcoordinationd |
| product (v2) | StoreKitUIService, ProductPageExtension, appstorecomponentsd e os nomes curtos correspondentes |

O monitor observa presença antes de selecionar os seis maiores consumidores
de CPU. `n` identifica a passagem, `live` a presença na última passagem e
`seen` a presença em alguma passagem. Um processo breve pode não aparecer.
As primeiras 60 passagens emitem amostras na primeira leitura, nas mudanças
de presença e enquanto a interface principal ou a ficha remota está presente (v2). A recuperação guarda
totais mesmo depois desse limite. O buffer circular pode perder a referência
inicial. O leitor usa a última leitura completa e prefere `final` em empate.

Os contadores de TCP são cumulativos, por último nome associado ao socket.
`try` conta a passagem por tcp_usr_connect_common, `up` a transição de
SYN_SENT para ESTABLISHED, `reject` os erros iniciais exceto EINPROGRESS e
EALREADY e `closeerr` o erro ainda pendente ao fechar. `errno` guarda o
último erro observado no grupo. Um erro já consumido pode não aparecer.
São eventos independentes. Não some tentativas e conexões nem calcule uma
taxa de sucesso a partir deles.

A comparação usa a última amostra completa anterior à detecção da interface principal ou ficha remota,
quando disponível. Mesmo nessa janela pode haver atividade em segundo plano.
O nome de socket é curto, pode mudar e não identifica uma requisição. A
coleta não registra IPs, URLs, conteúdo ou dados da conta. Não captura QUIC,
conexões já abertas, DNS, TLS ou status HTTP. Só a comparação com o que foi
visto na tela permite decidir onde investigar em seguida.

## Validação de desenvolvimento

```sh
python3 tools/test_store_catalog.py
python3 tools/test_store_report.py
python3 tools/test_store_jobs.py
python3 tools/test_store_netprobe.py
# O teste abaixo usa Playwright com WebKit e respostas simuladas.
python3 tools/test_store_web.py
```

O fluxo `S21 Store checks` verifica também a aplicação no XNU 8796.141.3.
A compilação completa do kernel é uma etapa separada do fluxo `xnu`.
