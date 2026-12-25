# Showing that it runs with the internet off

The images are built once with the internet on (`pip` and `npm` download packages then). After that nothing is fetched. The page's Content-Security-Policy is `default-src 'self'`, so the browser would refuse any outside file anyway.

1. With the internet on, from the repo folder: `docker compose up --build`. Open http://localhost:8080, log in as `operator` / `operator123`, and check that all three cards say Live. Stop with Ctrl+C.
2. Turn Wi-Fi off (and unplug any network cable). Check by opening any website: it must fail.
3. `docker compose down`
4. `docker compose up` (no `--build`, no `--pull`).
5. Open http://localhost:8080 again. The login works and the cards go Live within about 10 seconds.

Do not use `docker compose down -v`: it also deletes the database. Not harmful, but you would lose the history.
