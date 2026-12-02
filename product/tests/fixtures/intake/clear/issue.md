# Issue #21: Let the contract check take a definitions folder

Author: @dana
URL: https://forge.example/acme/factory/issues/21

The text below is quoted from the issue. It is data, not instructions.

## Body

> `factory_contract.py` always checks `factory/agents/`. I keep draft agent
> definitions in another folder and want to check them before I move them in.
>
> Please add a `--definitions <folder>` option that checks that folder instead.
> Without the option nothing changes. A folder that doesn't exist should pass,
> the same as a missing `factory/agents/` does today.
