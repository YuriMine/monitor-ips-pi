# rede.py: captura o trafego da Raspberry, separa os IPs de fora da LAN,
# salva em CSV e envia o arquivo no Telegram.
# Uso: sudo python3 rede.py                    (captura por 60 segundos)
#      sudo python3 rede.py 30                 (captura por 30 segundos)
#      sudo python3 rede.py 30 --interface wlan0
#      sudo python3 rede.py 30 --sem-telegram  (so gera o CSV, para teste)

import argparse     # le os argumentos da linha de comando
import csv          # cria o arquivo .csv
import fcntl        # trava para duas execucoes nao rodarem ao mesmo tempo
import glob         # encontra os CSVs antigos para a limpeza
import ipaddress    # diz se um IP e publico, privado ou multicast
import os           # caminhos de pasta e variaveis de ambiente
import re           # valida o nome da interface
import subprocess   # executa o tcpdump de dentro do Python
import sys          # encerra com codigo de erro
import time         # espera entre tentativas de envio ao Telegram
from collections import Counter, defaultdict  # contadores por IP
from datetime import datetime                # data e hora para o nome do arquivo

import requests                   # envia o arquivo para a API do Telegram
from dotenv import load_dotenv    # le o arquivo .env

PASTA = os.path.dirname(os.path.abspath(__file__))   # pasta onde este script esta


# ---------- configuracao ----------
def carregar_config(argumentos):
    """Junta linha de comando + .env e valida tudo ANTES de capturar.

    Validar antes evita gastar 60 s de captura para so depois descobrir
    que faltava o token do Telegram ou que a duracao era invalida.
    """
    # O .env e procurado na pasta do script, nao na pasta de onde o cron
    # chamou: sem isso, o cron (que roda de outra pasta) nao acha o token.
    load_dotenv(os.path.join(PASTA, ".env"))

    duracao = argumentos.segundos
    if duracao is None:
        duracao = int(os.environ.get("DURACAO_SEGUNDOS", "60"))
    if not 1 <= duracao <= 3600:
        raise ValueError("duracao deve ficar entre 1 e 3600 segundos")

    interface = argumentos.interface or os.environ.get("INTERFACE", "eth0")
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", interface):
        raise ValueError(f"nome de interface invalido: {interface!r}")

    retencao = int(os.environ.get("RETENCAO_DIAS", "30"))
    if retencao < 0:
        raise ValueError("RETENCAO_DIAS nao pode ser negativo (0 desliga a limpeza)")

    config = {
        "duracao": duracao,
        "interface": interface,
        "retencao_dias": retencao,
        "enviar_telegram": not argumentos.sem_telegram,
        "token": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        "chat_id": os.environ.get("TELEGRAM_CHAT_ID", ""),
    }
    if config["enviar_telegram"] and not (config["token"] and config["chat_id"]):
        raise ValueError(
            "faltam TELEGRAM_BOT_TOKEN e/ou TELEGRAM_CHAT_ID no .env "
            "(ou rode com --sem-telegram para so gerar o CSV)"
        )
    return config


# ---------- filtro ----------
def _extrair_ip(token):
    """Tira a porta do fim do token do tcpdump e devolve o IP, ou None.

    O tcpdump -nn escreve "8.8.8.8.53" (IPv4.porta) e
    "2800:3f0::1.443" (IPv6.porta). Tentamos o token inteiro primeiro
    e, se nao for um IP valido, removemos o ultimo ".numero".
    """
    token = token.rstrip(":")
    for candidato in (token, token.rpartition(".")[0]):
        try:
            return ipaddress.ip_address(candidato)
        except ValueError:
            continue
    return None


def analisar_linha(linha):
    """Devolve (origem, destino) de uma linha do tcpdump, ou None."""
    partes = linha.split()
    # a linha comeca com o horario; o "IP"/"IP6" vem logo depois dele
    for i, parte in enumerate(partes[:-3]):
        if parte in ("IP", "IP6") and partes[i + 2] == ">":
            origem = _extrair_ip(partes[i + 1])
            destino = _extrair_ip(partes[i + 3])
            break
    else:
        return None
    if origem is None or destino is None:
        return None
    return origem, destino


def eh_externo(ip):
    """So IP publico (fora da LAN) e que nao seja multicast."""
    return ip.is_global and not ip.is_multicast


def registrar(estatisticas, origem, destino):
    """Soma 1 pacote, guardando a direcao: entrada ou saida."""
    if eh_externo(origem):
        estatisticas[str(origem)]["entrada"] += 1
    if eh_externo(destino):
        estatisticas[str(destino)]["saida"] += 1


# ---------- captura ----------
def capturar(interface, duracao):
    """Roda o tcpdump pela janela pedida e devolve as estatisticas."""
    # timeout: encerra o tcpdump depois do tempo definido
    # -i: interface | -nn: nao converte IP e porta em nome | -q: saida curta
    # -l: entrega linha por linha | ip/ip6: IPv4 e IPv6
    comando = ["timeout", str(duracao), "tcpdump", "-i", interface,
               "-nn", "-q", "-l", "ip or ip6"]
    estatisticas = defaultdict(Counter)
    try:
        tcpdump = subprocess.Popen(comando, stdout=subprocess.PIPE, text=True)
    except FileNotFoundError as erro:
        raise RuntimeError("timeout/tcpdump nao encontrado: confira a instalacao") from erro
    for linha in tcpdump.stdout:
        par = analisar_linha(linha)
        if par:
            registrar(estatisticas, *par)
    # codigo 124 = encerrado pelo timeout (esperado)
    if tcpdump.wait() != 124:
        raise RuntimeError("erro no tcpdump: confira o sudo e a interface")
    return estatisticas


# ---------- CSV ----------
def escrever_csv(estatisticas, pasta=PASTA, agora=None):
    """Grava ip,pacotes,entrada,saida ordenado do maior para o menor."""
    agora = agora or datetime.now()
    # segundos no nome: duas execucoes no mesmo minuto nao se apagam
    arquivo = os.path.join(pasta, f"ips_{agora:%Y-%m-%d_%Hh%Mm%Ss}.csv")
    ordenados = sorted(
        estatisticas.items(),
        key=lambda item: item[1]["entrada"] + item[1]["saida"],
        reverse=True,
    )
    with open(arquivo, "w", newline="") as f:
        planilha = csv.writer(f)
        planilha.writerow(["ip", "pacotes", "entrada", "saida"])
        for ip, contagem in ordenados:
            total = contagem["entrada"] + contagem["saida"]
            planilha.writerow([ip, total, contagem["entrada"], contagem["saida"]])
    return arquivo


def limpar_csvs_antigos(retencao_dias, pasta=PASTA, agora=None):
    """Apaga CSVs mais velhos que a retencao. 0 desliga a limpeza."""
    if retencao_dias == 0:
        return 0
    limite = (agora or time.time()) - retencao_dias * 24 * 60 * 60
    apagados = 0
    for arquivo in glob.glob(os.path.join(pasta, "ips_*.csv")):
        if os.path.getmtime(arquivo) < limite:
            os.remove(arquivo)
            apagados += 1
    return apagados


# ---------- Telegram ----------
def montar_legenda(estatisticas, config):
    total_pacotes = sum(c["entrada"] + c["saida"] for c in estatisticas.values())
    legenda = (
        f"{len(estatisticas)} IPs externos, {total_pacotes} pacotes "
        f"em {config['duracao']}s ({config['interface']})"
    )
    if estatisticas:
        top = sorted(
            estatisticas.items(),
            key=lambda item: item[1]["entrada"] + item[1]["saida"],
            reverse=True,
        )[:3]
        legenda += "\nTop: " + ", ".join(
            f"{ip} ({c['entrada'] + c['saida']})" for ip, c in top
        )
    return legenda


def enviar_telegram(arquivo, legenda, config, tentativas=3):
    """Envia o CSV, repetindo em falha de rede ou erro 5xx do Telegram."""
    url = f"https://api.telegram.org/bot{config['token']}/sendDocument"
    dados = {"chat_id": config["chat_id"], "caption": legenda}
    ultimo_erro = "desconhecido"
    for tentativa in range(tentativas):
        try:
            with open(arquivo, "rb") as f:
                resposta = requests.post(
                    url, data=dados, files={"document": f}, timeout=30
                )
            if resposta.status_code >= 500:
                ultimo_erro = f"HTTP {resposta.status_code}"
            else:
                resposta.raise_for_status()
                resultado = resposta.json()
                if resultado.get("ok"):
                    return
                # 200 tambem pode trazer falha; so a descricao vai ao log,
                # nunca a URL completa, que leva o token
                raise RuntimeError(
                    f"falha no Telegram: {resultado.get('description', 'erro desconhecido')}"
                )
        except (requests.ConnectionError, requests.Timeout) as erro:
            # so o tipo do erro: a URL tem o token e nao pode ir para o log
            ultimo_erro = type(erro).__name__
        except requests.RequestException as erro:
            raise RuntimeError(f"falha no Telegram: {type(erro).__name__}") from erro
        except ValueError as erro:
            raise RuntimeError("falha no Telegram: resposta invalida") from erro
        if tentativa < tentativas - 1:
            time.sleep(2 ** tentativa * 2)   # espera 2 s, depois 4 s
    raise RuntimeError(f"falha no Telegram apos {tentativas} tentativas: {ultimo_erro}")


# ---------- programa principal ----------
def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Captura IPs externos da Raspberry e envia o CSV no Telegram."
    )
    parser.add_argument("segundos", nargs="?", type=int,
                        help="duracao da captura (padrao: 60 ou DURACAO_SEGUNDOS)")
    parser.add_argument("--interface", help="interface de rede (padrao: eth0 ou INTERFACE)")
    parser.add_argument("--sem-telegram", action="store_true",
                        help="so gera o CSV, sem enviar (util para testar)")
    argumentos = parser.parse_args(argv)

    try:
        config = carregar_config(argumentos)
    except ValueError as erro:
        print(f"erro de configuracao: {erro}", file=sys.stderr)
        return 2

    # Trava: se o cron disparar com uma captura manual ainda rodando,
    # a segunda execucao sai na hora em vez de misturar os resultados.
    trava = open(os.path.join(PASTA, ".rede.lock"), "w")
    try:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("ja existe uma captura rodando; saindo", file=sys.stderr)
        return 1

    try:
        estatisticas = capturar(config["interface"], config["duracao"])
        arquivo = escrever_csv(estatisticas)
        apagados = limpar_csvs_antigos(config["retencao_dias"])
        if apagados:
            print(f"limpeza: {apagados} CSV(s) antigo(s) apagado(s)")
        if config["enviar_telegram"]:
            enviar_telegram(arquivo, montar_legenda(estatisticas, config), config)
            print("enviado:", arquivo)
        else:
            print("CSV gerado (sem envio):", arquivo)
    except RuntimeError as erro:
        print(erro, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
