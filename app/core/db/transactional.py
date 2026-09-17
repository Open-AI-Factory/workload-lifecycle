from enum import Enum
from functools import wraps
from typing import Callable, ParamSpec, TypeVar

from app.core.db.session import session

P = ParamSpec("P")
R = TypeVar("R")


class Propagation(Enum):
    REQUIRED = "required"
    REQUIRED_NEW = "required_new"


class Transactional:
    def __init__(self, propagation: Propagation = Propagation.REQUIRED):
        self.propagation = propagation

    def __call__(self, function: Callable[P, R]) -> Callable[P, R]:
        @wraps(function)
        def decorator(*args, **kwargs) -> R:
            try:
                if self.propagation == Propagation.REQUIRED:
                    result = self._run_required(
                        function=function,
                        args=args,
                        kwargs=kwargs,
                    )
                elif self.propagation == Propagation.REQUIRED_NEW:
                    result = self._run_required_new(
                        function=function,
                        args=args,
                        kwargs=kwargs,
                    )
                else:
                    result = self._run_required(
                        function=function,
                        args=args,
                        kwargs=kwargs,
                    )
            except Exception as e:
                session.rollback()
                raise e

            return result

        return decorator

    def _run_required(self, function: Callable[P, R], args, kwargs) -> R:
        result = function(*args, **kwargs)
        session.commit()
        return result

    def _run_required_new(self, function: Callable[P, R], args, kwargs) -> R:
        session.begin_nested()
        result = function(*args, **kwargs)
        session.commit()
        return result
