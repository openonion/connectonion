# A connection failure before a REM turn

A WeChat catchup saved a page and verified its citations. The next worker could not open its Codex workspace. Even a successful HTTP check told us little about whether that worker could reach the account service.

REM already retried discovery on the same connection. A persistent error on that connection could consume every attempt. We now let a new worker close the stalled process, wait briefly and try one fresh connection within the original deadline. This costs extra startup time when the service is down. Restricting recovery to the account check before thread startup prevents it from replaying a turn that may have written files.

There is a separate question when a reader asks for a missing page. A full catchup may have an unrelated task in progress. Resetting the source cursor would read conversations that were already processed. The new single-page option takes the IDs retained for that page, reopens them under current source permissions and checks the saved citations. The interrupted queue keeps its place.
