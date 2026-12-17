##import dataclasses
##import functools
##import types
##from typing import ClassVar
##from inspect import Parameter, Signature, get_annotations, getattr_static, signature
##from dataclasses import KW_ONLY, fields, field
##
##_POSITIONAL = (Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD)
##_NAMED = (Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD, Parameter.KEYWORD_ONLY)
##
##
##def _has_instance_dict(cls):
##    """True if instances get a __dict__ (some class in the MRO isn't fully slotted)."""
##    return any("__dict__" in vars(c) for c in cls.__mro__ if c is not object)
##
##
##def _settable_in_mro(cls, name):
##    """True if `name` is a settable attribute (slot, property, descriptor) somewhere in the MRO."""
##    if name.startswith("__") and name.endswith("__"):
##        return False
##    try:
##        attr = getattr_static(cls, name)
##    except AttributeError:
##        return False
##    return hasattr(type(attr), "__set__")
##
##
##def _parent_init(cls):
##    """The __init__ that super().__init__ reaches from cls, or None if that is object's."""
##    for klass in cls.__mro__[1:]:
##        if "__init__" in vars(klass):
##            return None if klass is object else vars(klass)["__init__"]
##    return None
##
##
##def _params_without_self(func):
##    """A function's real parameters (its effective ones if we wrapped it), minus self."""
##    sig = getattr(func, "__effective_signature__", None)
##    if sig is not None:
##        return list(sig.parameters.values())
##    return list(signature(func).parameters.values())[1:]
##
##
##def _effective_signature(cls, init):
##    """The parameters a call to cls really accepts.
##
##    A hand-written __init__ that passes *args / **kwargs on to super().__init__ hides the
##    parent's parameters. Put them back: the parent's positional parameters where *args is,
##    and its keyword parameters where **kwargs is.
##    """
##    own = _params_without_self(init)
##    var_pos = any(p.kind is Parameter.VAR_POSITIONAL for p in own)
##    var_kw = any(p.kind is Parameter.VAR_KEYWORD for p in own)
##    named_own = [p for p in own if p.kind in _NAMED]
##    parent = _parent_init(cls)
##    if parent is None or not (var_pos or var_kw):
##        return Signature(named_own)
##
##    own_names = {p.name for p in named_own}
##    parent_params = [p for p in _params_without_self(parent)
##                     if p.kind in _NAMED and p.name not in own_names]
##    before = [p for p in named_own if p.kind in _POSITIONAL]
##    own_kwonly = [p for p in named_own if p.kind is Parameter.KEYWORD_ONLY]
##    parent_pos = [p for p in parent_params if p.kind in _POSITIONAL] if var_pos else []
##    parent_kw = [
##        p.replace(kind=Parameter.KEYWORD_ONLY)
##        for p in parent_params
##        if p not in parent_pos and (var_kw or p.kind is Parameter.KEYWORD_ONLY)
##    ]
##    try:
##        return Signature(before + parent_pos + own_kwonly + parent_kw)
##    except ValueError:
##        # e.g. a parent's required argument would follow one of B's defaults:
##        # Python can't express that positionally, so make the parent's keyword-only.
##        parent_pos = [p.replace(kind=Parameter.KEYWORD_ONLY) for p in parent_pos]
##        return Signature(before + own_kwonly + parent_pos + parent_kw)
##
##
##class _Removed:
##    """Stands in for an excluded field, so the object has no such attribute at all."""
##
##    def __init__(self, name):
##        self.name = name
##
##    def __get__(self, obj, owner=None):
##        if obj is None:
##            raise AttributeError(f"type object {owner.__qualname__!r} has no attribute "
##                                 f"{self.name!r}")
##        raise AttributeError(f"{type(obj).__qualname__!r} object has no attribute "
##                             f"{self.name!r}")
##
##    def __set__(self, obj, value):
##        raise AttributeError(f"{type(obj).__qualname__!r} object has no attribute "
##                             f"{self.name!r} (it is excluded)")
##
##    def __delete__(self, obj):
##        self.__set__(obj, None)
##
##
##class _DictAttr:
##    """Gives a field back its ordinary instance storage under a base's _Removed."""
##
##    def __init__(self, name):
##        self.name = name
##
##    def __get__(self, obj, owner=None):
##        if obj is None:
##            return self
##        try:
##            return obj.__dict__[self.name]
##        except KeyError:
##            raise AttributeError(f"{type(obj).__qualname__!r} object has no attribute "
##                                 f"{self.name!r}") from None
##
##    def __set__(self, obj, value):
##        obj.__dict__[self.name] = value
##
##    def __delete__(self, obj):
##        try:
##            del obj.__dict__[self.name]
##        except KeyError:
##            raise AttributeError(self.name) from None
##
##
##def _hide_base_fields(cls, names):
##    """Redeclare inherited fields on cls as ClassVar, which takes them out of __init__,
##    repr, ==, fields(), asdict() and slots. Returns their real names."""
##    base_fields = {}
##    for base in reversed(cls.__mro__[1:]):
##        if dataclasses.is_dataclass(base):
##            base_fields.update((f.name, f) for f in dataclasses.fields(base))
##    ann = dict(get_annotations(cls))
##    removed = []
##    for n in names:
##        if n in ann:
##            raise TypeError(f"{cls.__qualname__}: {n!r} is declared on "
##                            f"{cls.__qualname__} itself; delete it there instead")
##        real = n if n in base_fields else (
##            "_" + n if not n.startswith("_") and "_" + n in base_fields else None)
##        if real is None:
##            raise TypeError(f"{cls.__qualname__}: exclude names {n!r}, "
##                            "which is not a field of any base class")
##        ann[real] = ClassVar
##        removed.append(real)
##    cls.__annotations__ = ann
##    return removed
##
##
##def _remove_attributes(cls, removed):
##    """Hide excluded names from the object and the class, and give any field a subclass
##    declares again its storage back."""
##    for n in removed:
##        setattr(cls, n, _Removed(n))
##    for f in dataclasses.fields(cls):
##        if isinstance(getattr_static(cls, f.name, None), _Removed):
##            slot = next((vars(c)[f.name] for c in cls.__mro__
##                         if isinstance(vars(c).get(f.name), types.MemberDescriptorType)),
##                        None)
##            setattr(cls, f.name, slot if slot is not None else _DictAttr(f.name))
##
##
##def _reorder(cls, eff, arg_order):
##    """Put the arguments named in arg_order first, as positional, in that order.
##
##    Names may be written without a protected field's underscore. Keyword-only arguments
##    (e.g. from kw_only=True) may be listed too: they become positional here.
##    """
##    params = eff.parameters
##    chosen = []
##    for n in arg_order:
##        real = n if n in params else ("_" + n if "_" + n in params else None)
##        if real is None:
##            raise TypeError(f"{cls.__qualname__}: arg_order names {n!r}, "
##                            "which is not an __init__ argument")
##        if real in chosen:
##            raise TypeError(f"{cls.__qualname__}: arg_order names {n!r} twice")
##        if params[real].kind is Parameter.POSITIONAL_ONLY:
##            raise TypeError(f"{cls.__qualname__}: arg_order can't move "
##                            f"positional-only argument {n!r}")
##        chosen.append(real)
##    first = [params[n].replace(kind=Parameter.POSITIONAL_OR_KEYWORD) for n in chosen]
##    rest_pos = [p for p in params.values() if p.kind in _POSITIONAL and p.name not in chosen]
##    rest_kw = [p for p in params.values()
##               if p.kind is Parameter.KEYWORD_ONLY and p.name not in chosen]
##    defaulted = None
##    for p in first + rest_pos:
##        if p.default is not Parameter.empty:
##            defaulted = p.name
##        elif defaulted:
##            raise TypeError(
##                f"{cls.__qualname__}: arg_order puts required argument {p.name!r} after "
##                f"{defaulted!r}, which has a default. List {p.name!r} earlier, or give it "
##                "a default."
##            )
##    return Signature(first + rest_pos + rest_kw)
##
##
##def _accept_extra_kwargs(cls, init, arg_order=None):
##    """Wrap a dataclass __init__ so that:
##    - the parent's arguments reach a hand-written __init__ that forwards *args / **kwargs
##    - `name=` also fills a protected field/attribute `_name`
##    - unknown keyword arguments become extra attributes
##    - on slotted classes, names not defined in the MRO raise TypeError
##    - with arg_order, positional arguments are taken in that order
##    """
##    own = _params_without_self(init)
##    own_pos = [p for p in own if p.kind in _POSITIONAL]
##    own_named = {p.name for p in own if p.kind in _NAMED}
##    n_own_pos = sum(p.kind in _POSITIONAL for p in own)
##    var_pos = any(p.kind is Parameter.VAR_POSITIONAL for p in own)
##    var_kw = any(p.kind is Parameter.VAR_KEYWORD for p in own)
##
##    eff = _effective_signature(cls, init)
##    known = set(eff.parameters)
##    parent_pos = [p for p in list(eff.parameters.values())[n_own_pos:]
##                  if p.kind in _POSITIONAL and p.name not in own_named] if var_pos else []
##    all_fields = {f.name for f in dataclasses.fields(cls)}  # includes init=False fields
##    has_dict = _has_instance_dict(cls)
##    # Fields excluded here or by a base class (unless this class declares them again)
##    blocked = set().union(*(vars(c).get("__excluded_fields__", ()) for c in cls.__mro__))
##    blocked -= all_fields
##    ordered = _reorder(cls, eff, arg_order) if arg_order else None
##    if ordered is not None:
##        ordered_pos = [n for n, p in ordered.parameters.items() if p.kind in _POSITIONAL]
##
##    def resolve(owner, name):
##        """Return (attribute name, is_init_param), or (None, False) if it can't be set."""
##        protected = None if name.startswith("_") else "_" + name
##        if name in known:
##            return name, True
##        if protected in known:
##            return protected, True
##        if name in all_fields or _settable_in_mro(owner, name):
##            return name, False
##        if protected and (protected in all_fields or _settable_in_mro(owner, protected)):
##            return protected, False
##        return (name, False) if has_dict else (None, False)
##
##    def fail(self, msg):
##        raise TypeError(f"{type(self).__qualname__}.__init__() {msg}")
##
##    @functools.wraps(init)
##    def __init__(self, *args, **kwargs):
##        native, extra, unknown = {}, {}, []
##        if ordered is not None:
##            # Name the positional arguments by arg_order, then pass everything by keyword
##            if len(args) > len(ordered_pos):
##                fail(self, f"takes {len(ordered_pos)} positional arguments "
##                           f"but {len(args)} were given")
##            native.update(zip(ordered_pos, args))
##            args = ()
##        excluded = [k for k in kwargs
##                    if k in blocked or (not k.startswith("_") and "_" + k in blocked)]
##        if excluded:
##            names = ", ".join(repr(k) for k in excluded)
##            fail(self, f"got unexpected keyword argument(s) {names}: excluded from "
##                       f"{type(self).__qualname__}")
##        for k, v in kwargs.items():
##            target, is_param = resolve(type(self), k)
##            if target is None:
##                unknown.append(k)
##                continue
##            bucket = native if is_param else extra
##            if target in bucket:
##                fail(self, f"got multiple values for argument {target!r}")
##            bucket[target] = v
##        if unknown:
##            names = ", ".join(repr(k) for k in unknown)
##            fail(self, f"got unexpected keyword argument(s) {names}: "
##                       "not defined anywhere in the class's MRO")
##
##        own_kw = {k: v for k, v in native.items() if k in own_named}
##        forward = {k: v for k, v in native.items() if k not in own_named}
##        call_args = list(args)
##
##        if forward and not var_kw and var_pos:
##            # The parent's positional arguments were given by name, but this __init__
##            # can only pass them on through *args: put them back in order.
##            head, rest = call_args[:n_own_pos], call_args[n_own_pos:]
##            values = []
##            for i, p in enumerate(parent_pos):
##                if not forward:
##                    break
##                if i < len(rest):
##                    if p.name in forward:
##                        fail(self, f"got multiple values for argument {p.name!r}")
##                    values.append(rest[i])
##                elif p.name in forward:
##                    values.append(forward.pop(p.name))
##                elif p.default is not Parameter.empty:
##                    values.append(p.default)
##                else:
##                    fail(self, f"missing required argument {p.name!r}")
##            if values:
##                # *args follows this __init__'s own positional arguments, so those
##                # must be passed by position too
##                for p in own_pos[len(head):]:
##                    if p.name in own_kw:
##                        head.append(own_kw.pop(p.name))
##                    elif p.default is not Parameter.empty:
##                        head.append(p.default)
##                    else:
##                        fail(self, f"missing required argument {p.name!r}")
##            call_args = head + values + rest[len(values):]
##
##        if var_kw:
##            own_kw.update(forward)        # this __init__ passes them on via **kwargs
##        else:
##            extra.update(forward)         # nowhere to pass them: set them afterwards
##
##        init(self, *call_args, **own_kw)
##        for k, v in extra.items():
##            # object.__setattr__ also works on frozen dataclasses
##            object.__setattr__(self, k, v)
##
##    # Subclasses that forward *args see the order callers use
##    exported = ordered or eff
##    __init__.__effective_signature__ = exported
##
##    # What signature() shows: the effective parameters with public names
##    # (_secret -> secret), plus **kwargs for the extra attributes.
##    shown = []
##    for name, p in exported.parameters.items():
##        public = name[1:] if name.startswith("_") and not name.startswith("__") else name
##        if public != name and public not in exported.parameters:
##            p = p.replace(name=public)
##        shown.append(p)
##    shown.append(Parameter("kwargs", Parameter.VAR_KEYWORD))
##    self_param = next(iter(signature(init).parameters.values()))
##    __init__.__signature__ = signature(init).replace(parameters=[self_param, *shown])
##    return __init__
##
##
####def dataclass(cls=None, /, *, arg_order=None, exclude=None, **options):
##def dataclass(cls=None, /, *, arrange=None, exclude=None, **options):
##    """Drop-in replacement for dataclasses.dataclass whose __init__ accepts extra kwargs.
##
##    arg_order: names of __init__ arguments to put first, as positional, in that order.
##    The rest keep their usual order after them.
##    exclude: names of inherited fields to remove from this class entirely: from its
##    __init__, repr, ==, fields() and asdict(), and as an attribute of its objects.
##    A metaclass can also set them as __dataclass_exclude__.
##    """
##
##    def wrap(cls):
##        names = [*(exclude or ()), *cls.__dict__.get("__dataclass_exclude__", ())]
##        # Keep fields that a base class excluded out of this class too, unless it
##        # declares them again
##        own_ann = get_annotations(cls)
##        for c in cls.__mro__[1:]:
##            names += [n for n in vars(c).get("__excluded_fields__", ())
##                      if n not in own_ann and n not in names]
##        removed = _hide_base_fields(cls, names) if names else []
##        print(cls, options, removed)
##        cls = dataclasses.dataclass(cls, **options)  # slots=True returns a new class
##        _remove_attributes(cls, removed)
##        cls.__excluded_fields__ = frozenset(removed)
##        init = cls.__dict__.get("__init__")
##        if init is None:
##            if arrange: #arg_order:
##                raise TypeError(f"{cls.__qualname__}: arg_order needs the class to have "
##                                "its own __init__ (don't pass init=False)")
##            return cls  # inherits its parent's already-wrapped __init__
##        if hasattr(init, "__effective_signature__"):
##            return cls
##        cls.__init__ = _accept_extra_kwargs(cls, init, arrange)#arg_order)
##        return cls
##
##    # Supports both @dataclass and @dataclass(...)
##    return wrap if cls is None else wrap(cls)


import dataclasses
import functools
import types
import typing
from typing import ClassVar
from inspect import Parameter, Signature, get_annotations, getattr_static, signature

_POSITIONAL = (Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD)
_NAMED = (Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD, Parameter.KEYWORD_ONLY)


def _has_instance_dict(cls):
    """True if instances get a __dict__ (some class in the MRO isn't fully slotted)."""
    return any("__dict__" in vars(c) for c in cls.__mro__ if c is not object)


def _settable_in_mro(cls, name):
    """True if `name` is a settable attribute (slot, property, descriptor) somewhere in the MRO."""
    if name.startswith("__") and name.endswith("__"):
        return False
    try:
        attr = getattr_static(cls, name)
    except AttributeError:
        return False
    return hasattr(type(attr), "__set__")


def _parent_init(cls):
    """The __init__ that super().__init__ reaches from cls, or None if that is object's."""
    for klass in cls.__mro__[1:]:
        if "__init__" in vars(klass):
            return None if klass is object else vars(klass)["__init__"]
    return None


def _params_without_self(func):
    """A function's real parameters (its effective ones if we wrapped it), minus self."""
    sig = getattr(func, "__effective_signature__", None)
    if sig is not None:
        return list(sig.parameters.values())
    return list(signature(func).parameters.values())[1:]


def _effective_signature(cls, init):
    """The parameters a call to cls really accepts.

    A hand-written __init__ that passes *args / **kwargs on to super().__init__ hides the
    parent's parameters. Put them back: the parent's positional parameters where *args is,
    and its keyword parameters where **kwargs is.
    """
    own = _params_without_self(init)
    var_pos = any(p.kind is Parameter.VAR_POSITIONAL for p in own)
    var_kw = any(p.kind is Parameter.VAR_KEYWORD for p in own)
    named_own = [p for p in own if p.kind in _NAMED]
    parent = _parent_init(cls)
    if parent is None or not (var_pos or var_kw):
        return Signature(named_own)

    own_names = {p.name for p in named_own}
    parent_params = [p for p in _params_without_self(parent)
                     if p.kind in _NAMED and p.name not in own_names]
    before = [p for p in named_own if p.kind in _POSITIONAL]
    own_kwonly = [p for p in named_own if p.kind is Parameter.KEYWORD_ONLY]
    parent_pos = [p for p in parent_params if p.kind in _POSITIONAL] if var_pos else []
    parent_kw = [
        p.replace(kind=Parameter.KEYWORD_ONLY)
        for p in parent_params
        if p not in parent_pos and (var_kw or p.kind is Parameter.KEYWORD_ONLY)
    ]
    try:
        return Signature(before + parent_pos + own_kwonly + parent_kw)
    except ValueError:
        # e.g. a parent's required argument would follow one of B's defaults:
        # Python can't express that positionally, so make the parent's keyword-only.
        parent_pos = [p.replace(kind=Parameter.KEYWORD_ONLY) for p in parent_pos]
        return Signature(before + own_kwonly + parent_pos + parent_kw)


class _Removed:
    """Stands in for an excluded field, so the object has no such attribute at all."""

    def __init__(self, name):
        self.name = name

    def __get__(self, obj, owner=None):
        if obj is None:
            raise AttributeError(f"type object {owner.__qualname__!r} has no attribute "
                                 f"{self.name!r}")
        raise AttributeError(f"{type(obj).__qualname__!r} object has no attribute "
                             f"{self.name!r}")

    def __set__(self, obj, value):
        raise AttributeError(f"{type(obj).__qualname__!r} object has no attribute "
                             f"{self.name!r} (it is excluded)")

    def __delete__(self, obj):
        self.__set__(obj, None)


class _DictAttr:
    """Gives a field back its ordinary instance storage under a base's _Removed."""

    def __init__(self, name):
        self.name = name

    def __get__(self, obj, owner=None):
        if obj is None:
            return self
        try:
            return obj.__dict__[self.name]
        except KeyError:
            raise AttributeError(f"{type(obj).__qualname__!r} object has no attribute "
                                 f"{self.name!r}") from None

    def __set__(self, obj, value):
        obj.__dict__[self.name] = value

    def __delete__(self, obj):
        try:
            del obj.__dict__[self.name]
        except KeyError:
            raise AttributeError(self.name) from None


def _hide_base_fields(cls, names):
    """Redeclare inherited fields on cls as ClassVar, which takes them out of __init__,
    repr, ==, fields(), asdict() and slots. Returns their real names."""
    base_fields = {}
    for base in reversed(cls.__mro__[1:]):
        if dataclasses.is_dataclass(base):
            base_fields.update((f.name, f) for f in dataclasses.fields(base))
    ann = dict(get_annotations(cls))
    removed = []
    for n in names:
        if n in ann:
            raise TypeError(f"{cls.__qualname__}: {n!r} is declared on "
                            f"{cls.__qualname__} itself; delete it there instead")
        real = n if n in base_fields else (
            "_" + n if not n.startswith("_") and "_" + n in base_fields else None)
        if real is None:
            raise TypeError(f"{cls.__qualname__}: exclude names {n!r}, "
                            "which is not a field of any base class")
        ann[real] = ClassVar
        removed.append(real)
    cls.__annotations__ = ann
    return removed


def _remove_attributes(cls, removed):
    """Hide excluded names from the object and the class, and give any field a subclass
    declares again its storage back."""
    for n in removed:
        setattr(cls, n, _Removed(n))
    for f in dataclasses.fields(cls):
        if isinstance(getattr_static(cls, f.name, None), _Removed):
            slot = next((vars(c)[f.name] for c in cls.__mro__
                         if isinstance(vars(c).get(f.name), types.MemberDescriptorType)),
                        None)
            setattr(cls, f.name, slot if slot is not None else _DictAttr(f.name))


def _is_classvar(tp):
    if isinstance(tp, str):
        return tp.startswith(("ClassVar", "typing.ClassVar"))
    return tp is ClassVar or typing.get_origin(tp) is ClassVar


def _fix_required_after_defaults(cls):
    """Let a class add required fields after inherited fields that have defaults.

    Plain dataclasses refuse that ("non-default argument follows default argument").
    Such fields are made keyword-only for dataclasses' sake; their names are returned
    so the wrapper can make them positional again, ahead of the fields with defaults.
    """
    own_ann = get_annotations(cls)
    inherited = {}
    for base in reversed(cls.__mro__[1:]):
        if dataclasses.is_dataclass(base):
            inherited.update((f.name, f) for f in dataclasses.fields(base))
    seen_default = any(
        f.init and not f.kw_only and f.name not in own_ann
        and (f.default is not dataclasses.MISSING
             or f.default_factory is not dataclasses.MISSING)
        for f in inherited.values()
    )
    moved = []
    for name, tp in own_ann.items():
        if tp is dataclasses.KW_ONLY:
            break  # everything after this is keyword-only already
        if _is_classvar(tp):
            continue
        value = cls.__dict__.get(name, dataclasses.MISSING)
        if isinstance(value, dataclasses.Field):
            if not value.init or value.kw_only is True:
                continue
            has_default = (value.default is not dataclasses.MISSING
                           or value.default_factory is not dataclasses.MISSING)
        else:
            has_default = value is not dataclasses.MISSING
        if has_default:
            seen_default = True
        elif seen_default:
            if isinstance(value, dataclasses.Field):
                value.kw_only = True
            else:
                setattr(cls, name, dataclasses.field(kw_only=True))
            moved.append(name)
    return moved


def _reorder(cls, eff, arrange):
    """Put the arguments named in arrange first, as positional, in that order.

    Names may be written without a protected field's underscore. Keyword-only arguments
    (e.g. from kw_only=True) may be listed too: they become positional here.
    """
    params = eff.parameters
    chosen = []
    for n in arrange:
        real = n if n in params else ("_" + n if "_" + n in params else None)
        if real is None:
            raise TypeError(f"{cls.__qualname__}: arrange names {n!r}, "
                            "which is not an __init__ argument")
        if real in chosen:
            raise TypeError(f"{cls.__qualname__}: arrange names {n!r} twice")
        if params[real].kind is Parameter.POSITIONAL_ONLY:
            raise TypeError(f"{cls.__qualname__}: arrange can't move "
                            f"positional-only argument {n!r}")
        chosen.append(real)
    first = [params[n].replace(kind=Parameter.POSITIONAL_OR_KEYWORD) for n in chosen]
    rest_pos = [p for p in params.values() if p.kind in _POSITIONAL and p.name not in chosen]
    rest_kw = [p for p in params.values()
               if p.kind is Parameter.KEYWORD_ONLY and p.name not in chosen]
    defaulted = None
    for p in first + rest_pos:
        if p.default is not Parameter.empty:
            defaulted = p.name
        elif defaulted:
            raise TypeError(
                f"{cls.__qualname__}: arrange puts required argument {p.name!r} after "
                f"{defaulted!r}, which has a default. List {p.name!r} earlier, or give it "
                "a default."
            )
    return Signature(first + rest_pos + rest_kw)


def _accept_extra_kwargs(cls, init, arrange=None):
    """Wrap a dataclass __init__ so that:
    - the parent's arguments reach a hand-written __init__ that forwards *args / **kwargs
    - `name=` also fills a protected field/attribute `_name`
    - unknown keyword arguments become extra attributes
    - on slotted classes, names not defined in the MRO raise TypeError
    - with arrange, positional arguments are taken in that order
    """
    own = _params_without_self(init)
    own_pos = [p for p in own if p.kind in _POSITIONAL]
    own_named = {p.name for p in own if p.kind in _NAMED}
    n_own_pos = sum(p.kind in _POSITIONAL for p in own)
    var_pos = any(p.kind is Parameter.VAR_POSITIONAL for p in own)
    var_kw = any(p.kind is Parameter.VAR_KEYWORD for p in own)

    eff = _effective_signature(cls, init)
    known = set(eff.parameters)
    parent_pos = [p for p in list(eff.parameters.values())[n_own_pos:]
                  if p.kind in _POSITIONAL and p.name not in own_named] if var_pos else []
    all_fields = {f.name for f in dataclasses.fields(cls)}  # includes init=False fields
    has_dict = _has_instance_dict(cls)
    # Fields excluded here or by a base class (unless this class declares them again)
    blocked = set().union(*(vars(c).get("__excluded_fields__", ()) for c in cls.__mro__))
    blocked -= all_fields
    ordered = _reorder(cls, eff, arrange) if arrange else None
    if ordered is not None:
        ordered_pos = [n for n, p in ordered.parameters.items() if p.kind in _POSITIONAL]

    def resolve(owner, name):
        """Return (attribute name, is_init_param), or (None, False) if it can't be set."""
        protected = None if name.startswith("_") else "_" + name
        if name in known:
            return name, True
        if protected in known:
            return protected, True
        if name in all_fields or _settable_in_mro(owner, name):
            return name, False
        if protected and (protected in all_fields or _settable_in_mro(owner, protected)):
            return protected, False
        return (name, False) if has_dict else (None, False)

    def fail(self, msg):
        raise TypeError(f"{type(self).__qualname__}.__init__() {msg}")

    @functools.wraps(init)
    def __init__(self, *args, **kwargs):
        native, extra, unknown = {}, {}, []
        if ordered is not None:
            # Name the positional arguments by arrange, then pass everything by keyword
            if len(args) > len(ordered_pos):
                fail(self, f"takes {len(ordered_pos)} positional arguments "
                           f"but {len(args)} were given")
            native.update(zip(ordered_pos, args))
            args = ()
        excluded = [k for k in kwargs
                    if k in blocked or (not k.startswith("_") and "_" + k in blocked)]
        if excluded:
            names = ", ".join(repr(k) for k in excluded)
            fail(self, f"got unexpected keyword argument(s) {names}: excluded from "
                       f"{type(self).__qualname__}")
        for k, v in kwargs.items():
            target, is_param = resolve(type(self), k)
            if target is None:
                unknown.append(k)
                continue
            bucket = native if is_param else extra
            if target in bucket:
                fail(self, f"got multiple values for argument {target!r}")
            bucket[target] = v
        if unknown:
            names = ", ".join(repr(k) for k in unknown)
            fail(self, f"got unexpected keyword argument(s) {names}: "
                       "not defined anywhere in the class's MRO")
        if ordered is not None:
            missing = [n for n, p in ordered.parameters.items()
                       if p.default is Parameter.empty and n not in native]
            if missing:
                pos = all(ordered.parameters[n].kind in _POSITIONAL for n in missing)
                fail(self, f"missing {len(missing)} required "
                           f"{'positional ' if pos else ''}argument"
                           f"{'s' if len(missing) > 1 else ''}: "
                           + ", ".join(repr(n) for n in missing))

        own_kw = {k: v for k, v in native.items() if k in own_named}
        forward = {k: v for k, v in native.items() if k not in own_named}
        call_args = list(args)

        if forward and not var_kw and var_pos:
            # The parent's positional arguments were given by name, but this __init__
            # can only pass them on through *args: put them back in order.
            head, rest = call_args[:n_own_pos], call_args[n_own_pos:]
            values = []
            for i, p in enumerate(parent_pos):
                if not forward:
                    break
                if i < len(rest):
                    if p.name in forward:
                        fail(self, f"got multiple values for argument {p.name!r}")
                    values.append(rest[i])
                elif p.name in forward:
                    values.append(forward.pop(p.name))
                elif p.default is not Parameter.empty:
                    values.append(p.default)
                else:
                    fail(self, f"missing required argument {p.name!r}")
            if values:
                # *args follows this __init__'s own positional arguments, so those
                # must be passed by position too
                for p in own_pos[len(head):]:
                    if p.name in own_kw:
                        head.append(own_kw.pop(p.name))
                    elif p.default is not Parameter.empty:
                        head.append(p.default)
                    else:
                        fail(self, f"missing required argument {p.name!r}")
            call_args = head + values + rest[len(values):]

        if var_kw:
            own_kw.update(forward)        # this __init__ passes them on via **kwargs
        else:
            extra.update(forward)         # nowhere to pass them: set them afterwards

        init(self, *call_args, **own_kw)
        for k, v in extra.items():
            # object.__setattr__ also works on frozen dataclasses
            object.__setattr__(self, k, v)

    # Subclasses that forward *args see the order callers use
    exported = ordered or eff
    __init__.__effective_signature__ = exported

    # What signature() shows: the effective parameters with public names
    # (_secret -> secret), plus **kwargs for the extra attributes.
    shown = []
    for name, p in exported.parameters.items():
        public = name[1:] if name.startswith("_") and not name.startswith("__") else name
        if public != name and public not in exported.parameters:
            p = p.replace(name=public)
        shown.append(p)
    shown.append(Parameter("kwargs", Parameter.VAR_KEYWORD))
    self_param = next(iter(signature(init).parameters.values()))
    __init__.__signature__ = signature(init).replace(parameters=[self_param, *shown])
    return __init__


def dataclass(cls=None, /, *, arrange=None, exclude=None, **options):
    """Drop-in replacement for dataclasses.dataclass whose __init__ accepts extra kwargs.

    arrange: names of __init__ arguments to put first, as positional, in that order.
    The rest keep their usual order after them.
    A required field declared after an inherited field with a default is allowed
    without kw_only=True: required arguments are then put before those with defaults.
    exclude: names of inherited fields to remove from this class entirely: from its
    __init__, repr, ==, fields() and asdict(), and as an attribute of its objects.
    A metaclass can also set them as __dataclass_exclude__.
    """

    def wrap(cls):
        names = [*(exclude or ()), *cls.__dict__.get("__dataclass_exclude__", ())]
        # Keep fields that a base class excluded out of this class too, unless it
        # declares them again
        own_ann = get_annotations(cls)
        for c in cls.__mro__[1:]:
            names += [n for n in vars(c).get("__excluded_fields__", ())
                      if n not in own_ann and n not in names]
        removed = _hide_base_fields(cls, names) if names else []
        moved = [] if options.get("kw_only") else _fix_required_after_defaults(cls)
        cls = dataclasses.dataclass(cls, **options)  # slots=True returns a new class
        if not options.get("kw_only"):
            # Fields a base class moved stay positional here too
            kw_fields = {f.name for f in dataclasses.fields(cls) if f.kw_only}
            for c in cls.__mro__[1:]:
                moved += [n for n in vars(c).get("__auto_positional__", ())
                          if n in kw_fields and n not in moved]
        cls.__auto_positional__ = tuple(moved)
        _remove_attributes(cls, removed)
        cls.__excluded_fields__ = frozenset(removed)
        init = cls.__dict__.get("__init__")
        if init is None:
            if arrange:
                raise TypeError(f"{cls.__qualname__}: arrange needs the class to have "
                                "its own __init__ (don't pass init=False)")
            return cls  # inherits its parent's already-wrapped __init__
        if hasattr(init, "__effective_signature__"):
            return cls
        order = list(arrange or ())
        if moved:
            # Required fields first (inherited, then the moved ones), defaults after
            listed = set(order) | {"_" + n for n in order}
            params = list(signature(init).parameters.values())[1:]
            order += [p.name for p in params
                      if p.default is Parameter.empty and p.name not in listed
                      and (p.kind in _POSITIONAL or p.name in moved)]
        cls.__init__ = _accept_extra_kwargs(cls, init, order or None)
        return cls

    # Supports both @dataclass and @dataclass(...)
    return wrap if cls is None else wrap(cls)
