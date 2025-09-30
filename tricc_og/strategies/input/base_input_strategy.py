import abc

import logging

logger = logging.getLogger("default")

COMMON_PROCESS = [
        "triage",
        "emergency-care",
        "registration",
        "history-and-physical",
        "local-urgent-care",
        "acute-tertiary-care",
        "diagnostic-testing",
        "determine-diagnosis",
        "provide-counseling",
        "dispense-medications",
        "monitor-and-follow-up-of-patient",
        "alerts-reminders-education",
        "discharge-referral-of-patient",
        "charge-for-service",
        "record-and-report",
    ]

class BaseInputStrategy:
    input_path = None    
    code = None
    name = None
    
    def __init__(self, input_path, code=None, display=None):
        self.input_path = input_path
        self.code = code
        self.display = display



    ### walking function
    @abc.abstractmethod
    def execute(in_filepath, media_path):
        pass
