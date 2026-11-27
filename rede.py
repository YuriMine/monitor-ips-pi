# rede.py: captura o trafego da Raspberry, separa os IPs de fora da LAN,
# salva em CSV e envia o arquivo no Telegram.
# Uso: sudo python3 rede.py        (captura por 60 segundos)
#      sudo python3 rede.py 30     (captura por 30 segundos)

import csv          # cria o arquivo .csv
import ipaddress    # diz se um IP e publico, privado ou multicast
import os           # caminhos de pasta e variaveis de ambiente
import re           # procura os IPs dentro de cada linha (expressao regular)
import subprocess   # executa o tcpdump de dentro do Python
import sys          # le o argumento da linha de comando e encerra com erro
from collections import Counter   # contador: quantas vezes cada IP apareceu
from datetime import datetime     # data e hora para o nome do arquivo

import requests                   # envia o arquivo para a API do Telegram
from dotenv import load_dotenv    # le o arquivo .env

# ---------- configuracao ----------
INTERFACE = "eth0"                      # use wlan0 se a Rasp estiver no Wi-Fi
PASTA = os.path.dirname(os.path.abspath(__file__))   # pasta onde este script esta
# se foi passado um numero no comando, usa ele; senao, captura por 60 segundos
segundos = sys.argv[1] if len(sys.argv) > 1 else "60"
load_dotenv()                           # carrega token e chat do .env

# ---------- 1. captura ----------
# timeout: encerra o tcpdump depois do tempo definido
# -i: interface | -nn: nao converte IP e porta em nome | -q: saida curta
# -l: entrega linha por linha | ip: somente pacotes IPv4
comando = ["timeout", segundos, "tcpdump", "-i", INTERFACE, "-nn", "-q", "-l", "ip"]
# roda o comando e deixa o Python ler a saida dele como texto
tcpdump = subprocess.Popen(comando, stdout=subprocess.PIPE, text=True)

# ---------- 2. filtro ----------
ips = Counter()                  # comeca vazio: IP -> quantidade de pacotes
for linha in tcpdump.stdout:     # le cada pacote capturado
    # pega o IP de origem e o de destino (formato: IP origem > destino)
    par = re.search(r"IP (\d+\.\d+\.\d+\.\d+)\S* > (\d+\.\d+\.\d+\.\d+)", linha)
    for texto in par.groups() if par else []:   # linha sem IP e ignorada
        ip = ipaddress.ip_address(texto)        # transforma o texto em endereco IP
        # so IP publico (fora da LAN) e que nao seja multicast
        if ip.is_global and not ip.is_multicast:
            ips[texto] += 1                     # soma 1 pacote para esse IP
# espera o tcpdump terminar; codigo 124 = encerrado pelo timeout (esperado)
if tcpdump.wait() != 124:
    sys.exit("erro no tcpdump: confira o sudo e a interface")   # para o script

# ---------- 3. CSV ----------
# nome com data e hora, para uma execucao nao apagar a outra
arquivo = os.path.join(PASTA, f"ips_{datetime.now():%Y-%m-%d_%Hh%M}.csv")
with open(arquivo, "w", newline="") as f:       # cria o arquivo para escrita
    planilha = csv.writer(f)                    # objeto que escreve no formato CSV
    planilha.writerow(["ip", "pacotes"])        # primeira linha: cabecalho
    planilha.writerows(ips.most_common())       # IPs do que mais apareceu ao que menos

# ---------- 4. Telegram ----------
# endereco da API do bot para envio de documentos
url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendDocument"
# quem recebe e a legenda da mensagem
dados = {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "caption": f"{len(ips)} IPs externos"}
try:                                            # tenta enviar
    with open(arquivo, "rb") as f:              # abre o CSV em modo binario
        resposta = requests.post(url, data=dados, files={"document": f}, timeout=30)
    resposta.raise_for_status()                 # erro 4xx/5xx vira excecao
except requests.RequestException as erro:       # se o envio falhar
    # mostra so o tipo do erro: a URL tem o token e nao pode ir para o log
    sys.exit(f"falha no Telegram: {type(erro).__name__}")

try:                                            # a API responde em JSON
    resultado = resposta.json()                 # converte o corpo em dicionario
except ValueError:                              # corpo vazio ou fora do padrao
    sys.exit("falha no Telegram: resposta invalida")

if not resultado.get("ok"):                     # 200 tambem pode trazer falha
    # so a descricao: a URL completa leva o token e nao pode ir para o log
    sys.exit(f"falha no Telegram: {resultado.get('description', 'erro desconhecido')}")

print("enviado:", arquivo)                      # confirma no log
