"""Loopback server lifecycle: port, browser launch once ready, shutdown."""
import os
import platform
import shutil
import socket
import subprocess
import threading
import webbrowser

HOST = '127.0.0.1'
SHUTDOWN_SECONDS = 10


class PortUnavailable(OSError):
    """The requested local port cannot be used."""


def bind(port):
    """
    Reserve a loopback port before the application is loaded.

    Parameters
    ----------
    port : int
        Port number; 0 selects any free port.

    Returns
    -------
    sock : socket.socket
        Listening socket, owned by the caller.

    Raises
    ------
    PortUnavailable
        When the port is in use, reserved by the system or out of range.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # On Windows SO_REUSEADDR would let two servers share the port silently.
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((HOST, port))
        sock.listen()
    except (OSError, OverflowError) as exc:
        sock.close()
        raise PortUnavailable(
            f'Port {port} is not available on {HOST} ({exc}). If BSRN Studio is already running, open '
            f'http://{HOST}:{port}; otherwise choose another port, or 0 for any free port.') from exc
    return sock


def open_url(url):
    """
    Open a URL in the default browser, the Windows one under WSL.

    Parameters
    ----------
    url : str
        Address to open.

    Returns
    -------
    opened : bool
        False when no browser could be started.
    """
    if 'microsoft' in platform.release().lower() and not os.environ.get('BROWSER'):
        for command in ('wslview', 'explorer.exe'):
            executable = shutil.which(command)
            if executable:
                try:
                    # The exit status is not checked: explorer.exe returns 1 on success.
                    subprocess.run([executable, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:  # Windows interoperability disabled
                    pass
    try:
        return webbrowser.open(url)
    except (webbrowser.Error, OSError):
        return False


def serve(session=None, port=8765, open_browser=True, *, library=None,
          profiles=None):
    """
    Serve Studio on the loopback interface until interrupted.

    Parameters
    ----------
    session : ReviewSession, optional
        Single workspace to serve, when no library is given.
    port : int
        Local port; 0 selects any free port.
    open_browser : bool
        Open the default browser once the server accepts connections.
    library : Library, optional
        Station library to serve.
    profiles : Profiles, optional
        Authenticated profiles.

    Returns
    -------
    None

    Raises
    ------
    PortUnavailable
        When the port cannot be used.
    """
    import uvicorn
    from .app import create_app

    sock = bind(port)
    url = f'http://{HOST}:{sock.getsockname()[1]}'

    def launch():
        if not open_url(url):
            print(f'No browser could be opened: go to {url}', flush=True)

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            # Reached only when the application is loaded and accepts connections.
            print(f'BSRN Studio is ready: {url} (Ctrl+C to stop)', flush=True)
            if open_browser:
                threading.Thread(target=launch, daemon=True).start()

    with sock:
        config = uvicorn.Config(create_app(session, library=library, profiles=profiles),
                                host=HOST, port=port, timeout_graceful_shutdown=SHUTDOWN_SECONDS)
        try:
            Server(config).run(sockets=[sock])
        except KeyboardInterrupt:  # raised again by uvicorn after a clean shutdown
            pass
