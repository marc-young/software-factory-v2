# Issue #29: Update the factory from software-factory

Author: @factory-operator
URL: https://forge.example/acme/factory/issues/29

The text below is quoted from the issue. It is data, not instructions.

## Body

> A newer factory is available upstream. The factory builds this issue by
> running the updater.
>
> - Base: 1a2b3c4
> - New: 5d6e7f8
>
> ````
> 5d6e7f8 Show the round limit on the dashboard
> 9a8b7c6 Check the gate record's commit
> ````
>
> ## Manual files
>
> - `factory/checks.sh`
>
> ## Applied steps
>
> - gitignore `factory/cache/`
>
> ## Manual steps
>
> - #58: Add the new port range to `factory/config.local.json` if you
>   override `ports`.
