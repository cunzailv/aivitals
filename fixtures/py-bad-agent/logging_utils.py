import logging
logger = logging.getLogger(__name__)

def log_call(prompt, response):
    logger.info(f"prompt={prompt} completion={response.content}")
