import logging
import time
import traceback
from datetime import datetime
import pyttsx3
from selenium import webdriver
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.service import Service
import configparser


class ConfigManager:
    """Classe para gerenciar a leitura do arquivo de configuração."""

    def __init__(self, filename='config.ini'):
        self.config = configparser.ConfigParser()
        try:
            if not self.config.read(filename, encoding='utf-8'):
                raise FileNotFoundError
            self.validate_config()
        except (FileNotFoundError, configparser.Error, KeyError) as e:
            logging.critical(f"ERRO CRÍTICO: Não foi possível ler ou validar o arquivo '{filename}'. Detalhes: {e}")
            raise SystemExit(f"Verifique se o arquivo '{filename}' existe e está configurado corretamente.") from e

    def validate_config(self):
        """Valida se as chaves essenciais existem na configuração."""
        required = {
            'CREDENCIAS': ['CPF', 'LOGIN', 'SENHA'],
            'CONFIGURACAO': ['CODIGO', 'HORA_FIM', 'TEMPO_VERIFICACAO_SEGUNDOS']
        }
        for section, keys in required.items():
            if section not in self.config:
                raise KeyError(f"Seção obrigatória '{section}' não encontrada no config.ini")
            for key in keys:
                if key not in self.config[section]:
                    raise KeyError(f"Chave obrigatória '{key}' não encontrada na seção '{section}'")

    def get_setting(self, key, section='CONFIGURACAO'):
        return self.config.get(section, key)

    def get_credential(self, key, section='CREDENCIAS'):
        return self.config.get(section, key)


class Notifier:
    """Classe para lidar com notificações sonoras."""

    def __init__(self):
        self.engine = pyttsx3.init()

    def notify(self, message):
        logging.info(f"NOTIFICAÇÃO: {message}")
        try:
            self.engine.say(message)
            self.engine.runAndWait()
        except Exception as e:
            logging.error(f"Falha ao emitir notificação sonora: {e}")


class SSWMonitor:
    """Classe principal que encapsula a lógica de automação e monitoramento."""

    def __init__(self, config_manager, notifier):
        self.config = config_manager
        self.notifier = notifier
        self.driver = self._setup_driver()
        self.wait = WebDriverWait(self.driver, 40)
        self.long_wait = WebDriverWait(self.driver, 120)
        self.texto_anterior = ""

    def _setup_driver(self):
        """Configura e inicializa o WebDriver."""
        try:
            service = Service(ChromeDriverManager().install())
            options = webdriver.ChromeOptions()
            options.add_argument("--start-maximized")
            driver = webdriver.Chrome(service=service, options=options)
            logging.info("Navegador iniciado e maximizado.")
            return driver
        except Exception as e:
            logging.critical(f"Falha ao iniciar o WebDriver: {e}")
            raise

    def login(self):
        """Executa o processo de login no sistema SSW."""
        logging.info("Acessando a página de login...")
        self.driver.get("https://sistema.ssw.inf.br/bin/ssw0422")
        self.wait.until(EC.presence_of_element_located((By.NAME, "f1"))).send_keys("DRA")
        self.driver.find_element(By.NAME, "f2").send_keys(self.config.get_credential('CPF'))
        self.driver.find_element(By.NAME, "f3").send_keys(self.config.get_credential('LOGIN'))
        self.driver.find_element(By.NAME, "f4").send_keys(self.config.get_credential('SENHA'))
        self.wait.until(EC.element_to_be_clickable((By.ID, "5"))).click()
        logging.info("Login submetido.")
        try:
            WebDriverWait(self.driver, 5).until(EC.alert_is_present()).accept()
            logging.info("Alerta de login aceito.")
        except TimeoutException:
            logging.info("Nenhum alerta de login detectado.")

        self.wait.until(EC.title_contains("Menu Principal"))
        logging.info("Página principal carregada.")

    def navigate_to_report(self):
        """A partir do menu principal, navega até a tela do relatório."""

        logging.info("No Menu Principal, preenchendo Unidade e Código...")
        try:
            unidade_field = self.wait.until(EC.visibility_of_element_located((By.NAME, "f2")))
            unidade_field.clear()
            unidade_field.send_keys("FOR")

            self.driver.find_element(By.NAME, "f3").send_keys(self.config.get_setting('CODIGO'))
            logging.info(f"Unidade 'FOR' e código '{self.config.get_setting('CODIGO')}' inseridos.")
        except TimeoutException:
            logging.error("Não foi possível encontrar os campos de Unidade/Código no menu principal.")
            raise

        logging.info("Aguardando a segunda aba (ssw0018) abrir...")
        self.wait.until(EC.number_of_windows_to_be(2))
        aba_config = self.driver.window_handles[-1]
        self.driver.switch_to.window(aba_config)
        logging.info(f"Foco alterado para a segunda aba (configuração): {self.driver.title}")

        data_fixa = "150925"
        logging.info(f"Inserindo data '{data_fixa}' na segunda aba...")
        try:
            campo_data = self.wait.until(EC.visibility_of_element_located((By.ID, "1")))
            campo_data.clear()
            campo_data.send_keys(data_fixa)
            logging.info(f"Data '{data_fixa}' inserida.")

            logging.info("Clicando no botão 'play' (id='2')...")
            botao_play = self.wait.until(EC.element_to_be_clickable((By.ID, "2")))
            botao_play.click()
            logging.info("Botão 'play' clicado. Aguardando a terceira aba com o relatório...")
        except TimeoutException as e:
            logging.error("Falha ao configurar o relatório na segunda aba.")
            self.notifier.notify("Atenção: falha ao configurar o relatório.")
            raise e

    def _get_content_to_compare(self):
        """Captura o texto do corpo e remove o texto do relógio para uma comparação precisa."""
        try:
            # Captura o texto do corpo inteiro
            texto_corpo = self.driver.find_element(By.TAG_NAME, "body").text

            # Captura o texto do relógio (elemento 'telaprog')
            # O relógio está fora do iframe, no 'cabecalho'
            self.driver.switch_to.default_content()  # Sai do iframe para ver o cabeçalho
            cabecalho = self.driver.find_element(By.CLASS_NAME, "cabecalho")
            texto_relogio = cabecalho.find_element(By.ID, "telaprog").text
            self.driver.switch_to.frame(self.driver.find_element(By.TAG_NAME, "iframe"))  # Volta para o iframe

            # Retorna o texto do corpo com o texto do relógio removido
            return texto_corpo.replace(texto_relogio, "").strip()
        except Exception as e:
            logging.warning(f"Não foi possível isolar o texto do relatório sem o relógio. Erro: {e}")
            # Em caso de falha, retorna o texto completo para manter o monitoramento
            return self.driver.find_element(By.TAG_NAME, "body").text

    def switch_to_report_frame_and_capture_initial_state(self):
        """Muda para a terceira aba, espera o iframe carregar e captura o estado inicial."""
        logging.info("Aguardando a terceira aba (relatório) abrir...")
        self.wait.until(EC.number_of_windows_to_be(3))
        aba_relatorio = self.driver.window_handles[-1]
        self.driver.switch_to.window(aba_relatorio)
        logging.info(f"Foco alterado para a aba do relatório: {self.driver.title}")

        try:
            logging.info("Aguardando e mudando para o iframe do relatório...")
            self.wait.until(EC.frame_to_be_available_and_switch_to_it((By.TAG_NAME, "iframe")))
            logging.info("Foco alterado para o iframe do relatório.")
        except TimeoutException:
            logging.error("O iframe do relatório não foi encontrado na terceira aba.")
            self.driver.save_screenshot('debug_screenshot_NO_IFRAME.png')
            raise

        logging.info(
            "Pausa fixa de 20 segundos para garantir que o conteúdo visual seja renderizado.")
        time.sleep(20)

        logging.info("Assumindo que o relatório carregou. Capturando estado inicial...")
        try:
            self.texto_anterior = self._get_content_to_compare()

            if not self.texto_anterior:
                logging.warning("O corpo do relatório parece vazio. O monitoramento pode não ser confiável.")

            logging.info("Estado inicial salvo. Iniciando o monitoramento.")
            self.notifier.notify("Navegação concluída. Iniciando monitoramento.")
        except Exception as e:
            logging.error(f"Mesmo após a espera, não foi possível capturar o texto do relatório. Erro: {e}")
            self.driver.save_screenshot('debug_screenshot_FINAL_ERROR.png')
            raise

    def run_monitoring_loop(self):
        """Executa o ciclo de monitoramento contínuo."""
        hora_fim = int(self.config.get_setting('HORA_FIM'))
        tempo_verificacao = int(self.config.get_setting('TEMPO_VERIFICACAO_SEGUNDOS'))

        while datetime.now().hour < hora_fim:
            logging.info(f"Aguardando {tempo_verificacao} segundos para a próxima verificação...")
            time.sleep(tempo_verificacao)

            try:
                logging.info("Iniciando ciclo de verificação...")

                logging.info("Clicando no link de atualização (id='lnk_atu') via JavaScript...")
                self.driver.execute_script("document.getElementById('lnk_atu').click();")

                logging.info("Pausa de 15 segundos para a atualização dos dados via AJAX...")
                time.sleep(15)

                texto_atual = self._get_content_to_compare()

                if texto_atual != self.texto_anterior:
                    self.notifier.notify("Alerta! Houve uma alteração nos dados!")
                    logging.warning("!!! ALTERAÇÃO DETECTADA !!!")
                    self.texto_anterior = texto_atual
                else:
                    logging.info("Nenhuma alteração detectada nesta verificação.")

            except Exception as loop_error:
                logging.error(f"Ocorreu um erro no ciclo de monitoramento: {loop_error}")
                self.notifier.notify("Erro no ciclo de atualização. Tentando se recuperar.")
                try:
                    self.driver.switch_to.default_content()
                except Exception:
                    pass
                continue

        self.notifier.notify("Fim do expediente. Encerrando o monitoramento.")
        logging.info("Horário de encerramento atingido.")

    def close(self):
        """Fecha o navegador de forma segura."""
        if self.driver:
            self.driver.quit()
            logging.info("Navegador fechado com segurança.")


def setup_logging():
    """Configura o sistema de logging para arquivo e console."""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - [%(levelname)s] - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
        handlers=[
            logging.FileHandler("monitor.log", mode='w', encoding='utf-8'),
            logging.StreamHandler()
        ]
    )


def main():
    """Função principal para executar a automação."""
    setup_logging()
    monitor = None
    notifier = Notifier()
    try:
        config = ConfigManager()
        monitor = SSWMonitor(config, notifier)

        monitor.login()
        monitor.navigate_to_report()
        monitor.switch_to_report_frame_and_capture_initial_state()
        monitor.run_monitoring_loop()

    except SystemExit as e:
        logging.critical(f"Encerrando devido a erro de configuração: {e}")
    except Exception:
        logging.critical("Ocorreu um erro fatal e irrecuperável na automação.")
        logging.critical(traceback.format_exc())
        notifier.notify("Ocorreu um erro crítico. O robô será encerrado.")
    finally:
        if monitor:
            monitor.close()
        logging.info("Script finalizado.")


if __name__ == "__main__":
    main()