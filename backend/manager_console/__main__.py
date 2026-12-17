import argparse

from .api import ApiError, OrdersAPI
from .app import ManagerConsole
from .demo import DemoOrders


def main():
    parser = argparse.ArgumentParser(description="3DPrint. Консоль менеджера заказов")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--server", default="http://127.0.0.1:8000", help="адрес сервера без /api")
    mode.add_argument("--demo", action="store_true", help="учебная очередь без подключения к API")
    args = parser.parse_args()
    try:
        api = DemoOrders() if args.demo else OrdersAPI(args.server)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        ManagerConsole(api).run()
    finally:
        if not args.demo:
            try:
                api.logout()
            except ApiError:
                print("Сервер не подтвердил выход. Локальные данные сеанса удалены.")


if __name__ == "__main__":
    main()
