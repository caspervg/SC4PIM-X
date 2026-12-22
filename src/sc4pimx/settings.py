"""new_properties.xml Eval formulas reference these names through `from .settings import *`."""
from .config import load_settings


def Test(condition, true_value, false_value):
    return true_value if condition else false_value


def LessThan(left, right):
    return left < right


ItemOrderForPloppable = 1
ItemOrderForElementary = 2
ItemOrderForHighSchool = 5
ItemOrderForLibrary = 3
ItemOrderForCollege = 7
ItemOrderForMuseum = 6
bAdvancedUser = True

globals().update(load_settings())
