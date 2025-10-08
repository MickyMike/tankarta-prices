import os
import logging
import time
import datetime
import tempfile

from config import LOAD_TIMEOUT, LOAD_POLL_FREQUENCY, TANKARTA_USERNAME, TANKARTA_PASSWORD, TANKARTA_LOGIN_PAGE

import pandas as pd

from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as ec
from selenium.webdriver.support.ui import Select

log = logging.getLogger(__name__)


class NotLoaded(Exception):
    pass


def get_last_day_of_previous_month() -> str:
    today = datetime.date.today()
    last_day = today.replace(day=1) - datetime.timedelta(days=1)
    return last_day.strftime("%d.%m.%Y")


def get_first_day_of_previous_month() -> str:
    today = datetime.date.today()
    first_day = today.replace(day=1, month=today.month - 1)
    return first_day.strftime("%d.%m.%Y")


def wait_for_load(driver: webdriver.Firefox, element: str, locator: str = By.ID) -> None:
    try:
        log.info("Waiting to load %s", element)
        element_present = ec.presence_of_element_located((locator, element))
        WebDriverWait(driver, timeout=LOAD_TIMEOUT, poll_frequency=LOAD_POLL_FREQUENCY).until(element_present)
    except TimeoutException:
        log.error("Finding element %s timeouted after %d seconds", element, LOAD_TIMEOUT)
        raise NotLoaded


def tankarta_login(driver: webdriver.Firefox) -> None:
    driver.get(TANKARTA_LOGIN_PAGE)

    try:
        wait_for_load(driver, "login")
    except NotLoaded:
        log.warning("Login page not loaded, retrying")
        driver.get(TANKARTA_LOGIN_PAGE)

    log.info("Filling in username")
    username_area = driver.find_element(By.ID, "login")
    username_area.send_keys(TANKARTA_USERNAME)

    log.info("Filling in password")
    password_area = driver.find_element(By.ID, "pwd")
    password_area.send_keys(TANKARTA_PASSWORD)

    log.info("Pressing submit button")
    login_button = driver.find_element(By.ID, "submit")
    ActionChains(driver).click(on_element=login_button).perform()


def get_new_prices() -> str:
    # options = webdriver.FirefoxOptions()
    # options.add_argument("--headless")
    #
    # driver = webdriver.Firefox(options=options)

    options = webdriver.ChromeOptions()
    # options.add_argument("--headless=new")
    driver = webdriver.Chrome(options=options)

    tankarta_login(driver)

    try:
        wait_for_load(driver, element="//div[@data-widget='Price']", locator=By.XPATH)
    except NotLoaded:
        log.warning("Prices page not loaded, retrying to click the login button")
        login_button = driver.find_element(By.ID, "submit")
        ActionChains(driver).click(on_element=login_button).perform()
        wait_for_load(driver, element="//div[@data-widget='Price']", locator=By.XPATH)

    price_box = driver.find_element(By.XPATH, "//div[@data-widget='Price']")
    prices = price_box.text

    retry_counter = 1
    while not prices and retry_counter <= 10:
        log.info("Prices not loaded, retrying (%d/10)", retry_counter)
        time.sleep(1)
        price_box = driver.find_element(By.XPATH, "//div[@data-widget='Price']")
        prices = price_box.text
        retry_counter += 1

    driver.quit()

    return prices


def get_tankarta_transactions() -> tuple[int, int, int]:
    def _firefox_driver():
        options = webdriver.FirefoxOptions()
        options.add_argument("--headless")

        options.set_preference("browser.download.folderList", 2)
        options.set_preference("browser.download.manager.showWhenStarting", False)
        options.set_preference("browser.download.dir", tempdir)

        return webdriver.Firefox(options=options)

    def _chrome_driver():
        options = webdriver.ChromeOptions()
        options.add_experimental_option("prefs", {
            "download.default_directory": tempdir,
            "download.prompt_for_download": False,
        })

        return webdriver.Chrome(options=options)

    with tempfile.TemporaryDirectory() as tempdir:
        log.info("Created temporary directory %s", tempdir)

        driver = _chrome_driver()

        tankarta_login(driver)

        try:
            wait_for_load(driver, element="nav__sub", locator=By.CLASS_NAME)
        except NotLoaded:
            log.warning("Prices page not loaded, retrying to click the login button")
            login_button = driver.find_element(By.ID, "submit")
            ActionChains(driver).click(on_element=login_button).perform()
            wait_for_load(driver, element="nav__sub", locator=By.CLASS_NAME)

        nav_menu = driver.find_element(By.CLASS_NAME, "nav__sub")

        transactions_path = nav_menu.find_element(By.XPATH, ".//a").get_attribute("data-ref")
        driver.get(f"https://business.tankarta.cz/{transactions_path}")

        wait_for_load(driver, element="filter-select", locator=By.ID)
        log.info("Waiting for loader overlay disapear")
        element_not_present = ec.element_to_be_clickable((By.ID, "filter-select"))
        WebDriverWait(driver, timeout=LOAD_TIMEOUT, poll_frequency=LOAD_POLL_FREQUENCY).until(element_not_present)

        time.sleep(5)
        select_filter_box = Select(driver.find_element(By.ID, "filter-select"))
        select_filter_box.select_by_value("7")  # cislo_karty filter

        select_filter_box.select_by_value("12")  # datum_prodeje filter

        cislo_karty = "7082749144817900023"
        first_day = get_first_day_of_previous_month()
        last_day = get_last_day_of_previous_month()

        filter_box_cislo_karty = driver.find_element(By.ID, "filter-cislo_karty")
        filter_box_cislo_karty.send_keys(cislo_karty)

        filter_box_datum = driver.find_element(By.ID, "filter-datum_prodeje-from")
        filter_box_datum.send_keys(first_day)

        filter_box_datum = driver.find_element(By.ID, "filter-datum_prodeje-to")
        filter_box_datum.send_keys(last_day)

        filter_submit_box = driver.find_element(By.XPATH, "//input[@value='OK']")
        filter_submit_box.click()

        while not os.listdir(tempdir):
            download_button = driver.find_element(By.XPATH, "//a[text()='Export do CSV']")
            ActionChains(driver).click(on_element=download_button).perform()
            time.sleep(0.5)

        driver.quit()

        df = pd.read_csv(f"{tempdir}/{os.listdir(tempdir)[0]}", sep=";")

        total_sum = pd.to_numeric(df["Celková cena"].str.replace(',', '.')).sum()
        discount = pd.to_numeric(df["Sleva"].str.replace(',', '.')).sum()
        total_sum_after_discount = pd.to_numeric(df["Celková cena po slevě"].str.replace(',', '.')).sum()

        return total_sum_after_discount or 0, discount or 0, total_sum or 0


def get_tank_ono_prices() -> str:
    def format(prices: str) -> str:
        log.info("Formatting...")
        prices = prices.split("LPG")[0]

        counter = 0
        c_list = []
        for c in prices:
            if c == "\n":
                counter += 1
                if counter % 3 != 0:
                    c_list.append("  ")
                    continue
            if counter % 3 == 2:
                continue
            c_list.append(c)

        return "".join(c_list)

    url = "https://m.tank-ono.cz/cz/index.php?page=cenik"

    # options = webdriver.FirefoxOptions()
    # options.add_argument("--headless")
    #
    # driver = webdriver.Firefox(options=options)

    options = webdriver.ChromeOptions()
    # options.add_argument("--headless=new")
    driver = webdriver.Chrome(options=options)
    driver.get(url)

    log.info("Getting Tank ONO prices")
    unformatted_prices = driver.find_element(By.CLASS_NAME, "divcenter").text

    prices = format(unformatted_prices)

    driver.quit()
    return prices

