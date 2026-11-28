"""Public lazy imports for the event-based synchronization package.

Keep this module lazy: wash.models imports wash.sync.models while Django is
loading models, so importing events here would create a circular import.
"""

def _event_function(name):
    def call(*args, **kwargs):
        from . import events
        return getattr(events, name)(*args, **kwargs)
    call.__name__ = name
    return call


apply_event = _event_function('apply_event')
event_dict = _event_function('event_dict')
serialize_instance = _event_function('serialize_instance')
syncing_disabled = _event_function('syncing_disabled')

__all__ = ['apply_event', 'event_dict', 'serialize_instance', 'syncing_disabled']
