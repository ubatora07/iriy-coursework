"""Локальный запуск: занятый порт не ведёт пользователя к чужому серверу."""
import argparse
import errno
import socket

HOST = '127.0.0.1'
DEFAULT_PORT = 4180


def reserve_local_socket(preferred_port=DEFAULT_PORT):
    """Резервируем первый доступный порт и передаём этот же socket серверу."""
    if not 1 <= preferred_port <= 65535:
        raise ValueError('Порт должен быть от 1 до 65535.')
    for port in range(preferred_port, 65536):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # SO_REUSEADDR на Windows допускает повторный bind чужого порта.
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind((HOST, port))
            listener.listen(2048)
            return listener
        except OSError as error:
            listener.close()
            if error.errno not in (errno.EADDRINUSE, errno.EACCES):
                raise
    raise OSError(errno.EADDRINUSE, 'Нет свободного локального порта начиная с ' + str(preferred_port))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Запуск Ирий на свободном локальном порту.')
    parser.add_argument('--port', type=int, default=DEFAULT_PORT, help='Начальный порт поиска (по умолчанию 4180).')
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('Порт должен быть от 1 до 65535.')

    import uvicorn
    with reserve_local_socket(args.port) as listener:
        port = listener.getsockname()[1]
        if port != args.port:
            print(f'Порт {args.port} недоступен. Выбран свободный порт {port}.', flush=True)
        print(f'Откройте http://{HOST}:{port}/', flush=True)
        print('Оставьте это окно открытым. Остановка сервера: Ctrl+C.', flush=True)
        server = uvicorn.Server(uvicorn.Config('app.main:app', host=HOST, port=port))
        try:
            server.run(sockets=[listener])
        except KeyboardInterrupt:
            pass
        return 0 if server.started else 1


if __name__ == '__main__':
    raise SystemExit(main())
