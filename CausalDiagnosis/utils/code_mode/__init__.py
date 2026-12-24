"""Programs written by a model, checked against allow lists and walked over plain data in a locked worker process.

checker.check refuses a program outside the language before anything runs and returns its call sites; walker.walk evaluates a
checked program with its size checks; worker.py is the child process that walks it and asks its host for every call;
host.run_program starts, serves and ends that worker. The package imports the standard library only and names no server, tool,
asset or file of any project: the host passes the offered names, the call functions and the receipt rule.
"""
