import logging

from antlr4 import *
from tricc_og.builders.cql.cqlLexer import cqlLexer
from tricc_og.builders.cql.cqlParser import cqlParser
from tricc_og.builders.cql.cqlVisitor import cqlVisitor
from tricc_og.builders.utils import clean_name
from tricc_og.models.base import  TriccStatic, TriccReference
from tricc_og.models.operation import TriccOperator, TriccOperation


logger = logging.getLogger("default")

EXPRESSION = 0
STRING = 1
NUMBER = 2
ANY = 3

# Names as tricc_oo spells them (tricc_oo/converters/cql_to_operation.py); an
# unmapped name falls through to NATIVE and is emitted verbatim, which produced
# `Count(...)` where XLSForm wants `count-selected(...)`. Only the operators og
# actually implements are listed.
FUNCTION_MAP = {
    'AgeInYears': TriccOperator.AGE_YEAR,
    'AgeInMonths': TriccOperator.AGE_MONTH,
    'AgeInDays': TriccOperator.AGE_DAY,
    'Coalesce': TriccOperator.COALESCE,
    'Concatenate': TriccOperator.CONCATENATE,
    'Count': TriccOperator.COUNT,
    'DateTimeToDecimal': TriccOperator.DATETIME_TO_DECIMAL,
    'DiagnosisList': TriccOperator.DIAGNOSIS_LIST,
    'DrugDosage':  TriccOperator.DRUG_DOSAGE,
    'GetRepeatedValue': TriccOperator.GET_REPEATED_VALUE,
    'Abs': TriccOperator.ABS,
    'CountSelected': TriccOperator.COUNT_SELECTED,
    'FormatDate': TriccOperator.FORMAT_DATE,
    'Length': TriccOperator.LENGTH,
    'Matches': TriccOperator.MATCHES,
    'Max': TriccOperator.MAX,
    'Min': TriccOperator.MIN,
    'NormalizeSpace': TriccOperator.NORMALIZE_SPACE,
    'Now': TriccOperator.NOW,
    'Sum': TriccOperator.SUM,
    'ToBoolean': TriccOperator.CAST_BOOLEAN,
    'ToString': TriccOperator.CAST_STRING,
    'Today': TriccOperator.TODAY,
    'HasQualifier': TriccOperator.HAS_QUALIFIER,
    'Integer': TriccOperator.CAST_INTEGER,
    'Izscore': TriccOperator.IZSCORE,
    'iZScore': TriccOperator.IZSCORE,
    'Round': TriccOperator.ROUND,
    'ToDate': TriccOperator.CAST_DATE,
    'ToDecimal': TriccOperator.CAST_NUMBER,
    'ToInteger': TriccOperator.CAST_INTEGER,
    'Zscore': TriccOperator.ZSCORE,
    'ZScore': TriccOperator.ZSCORE,
}
# TODO
# Min
# Max
# Round

class cqlToXlsFormVisitor(cqlVisitor):
    def __init__(self):
        self.xlsform_rows = []
        
    def resolve_scv(self, arg):
        
        # TODO 
        # look for the system, if not found fallback on default system
        # look for the code in the system
        # if no code or not found return None
        # if code found, return f"${{{clean_name(arg)}}}"
        if arg.startswith('"') and arg.endswith('"'):
            return TriccReference(arg[1:-1])
        else:
            return TriccReference(arg)
        #return f"${{{clean_name(arg[1:-1].lower())}}}"
        
    def translate(self, arg, type=ANY):
        return self.resolve_scv(arg) or str(arg)
    
    def visitExpressionDefinition(self, ctx):
        identifier = ctx.identifier().getText()
        expression = self.visit(ctx.expression())
        self.xlsform_rows.append({
            'type': 'calculate',
            'name': clean_name(identifier.lower()),
            'calculation': expression
        })
        return expression
        
    def visitIdentifier(self, arg):
        return self.translate(arg.getText(), 1)

    def visitChildren(self, ctx):
        return super().visitChildren(ctx)

    def aggregateResult(self, aggregate, nextResult):
        if aggregate is not None:
            if nextResult is None:
                return aggregate
            else:
                aggregate = aggregate if isinstance(aggregate, list) else [aggregate]
                return [
                    *aggregate,
                    nextResult
                ]
        else:
            return nextResult

    def visitExpression(self, ctx):
        return self.visitChildren(ctx)
    
    def visitThisInvocation(self, ctx):
        return '$this'

    def visitNullLiteral(self, ctx):
        return TriccOperation(TriccOperator.NULL, [])

    def visitTupleSelector(self, ctx):
        """``Tuple{ name: value, … }`` → TUPLE [name, value, …] (named call arguments,
        oo feature/20261123-dmn-named-overrides)."""
        reference = []
        for element in ctx.tupleElementSelector():
            name = element.referentialIdentifier().getText().strip('"')
            value = self.visit(element.expression())
            reference += [TriccStatic(name), value]
        return TriccOperation(TriccOperator.TUPLE, reference)

    def visitBooleanLiteral(self, ctx):
        literal = ctx.getChild(0).getText()
        if literal == "true":
            return TriccStatic(True)
        if literal == "false":
            return TriccStatic(False)
        return None
        
    def visitFunctionInvocation(self, ctx, operator=TriccOperator.NATIVE):
        if ctx.getChildCount() == 1:
            return self.visitFunctionInvocation(ctx.getChild(0))
        function_name = ctx.getChild(0).getText()
        if function_name in FUNCTION_MAP:
            operator = FUNCTION_MAP[function_name]
        # Add more function transformations here
        op = TriccOperation(operator)
        if operator == TriccOperator.NATIVE:
            op.reference = [
                function_name,
            ]
        args = ctx.paramList()
        if args:
            op.reference += [self.visit(arg) for arg in args.expression() if arg]
            

        return op
    
    def __std_function(self, ctx, operator=TriccOperator.NATIVE):
        args = ctx.expressions
        if args:
            args = [self.visit(arg) for arg in ctx.expression() if arg]
        op = TriccOperation(operator)
        op.reference = [
            *args
        ]

    def visitParenthesizedTerm(self, ctx):
        return TriccOperation(TriccOperator.PARENTHESIS, [self.visitChildren(ctx)])
    
    def visitMemberInvocation(self, ctx):
        return self.visitChildren(ctx)

    @staticmethod
    def _membership_keyword(ctx):
        """`in` or `contains`, whichever child token carries it."""
        for index in range(ctx.getChildCount()):
            text = ctx.getChild(index).getText().lower()
            if text in ("in", "contains"):
                return text
        return None

    def _membership_operation(self, ctx):
        keyword = self._membership_keyword(ctx)
        left = self.visit(ctx.expression(0))
        right = self.visit(ctx.expression(1))
        if keyword == "in":
            # 'option' in question  ->  selected(question, 'option')
            return TriccOperation(TriccOperator.SELECTED, [right, left])
        if keyword == "contains":
            return TriccOperation(TriccOperator.CONTAINS, [left, right])
        logger.warning(f"unsupported membership expression '{ctx.getText()}'")
        return None

    def visitMembershipExpression(self, ctx):
        return self._membership_operation(ctx)

    def visitNegateMembershipExpression(self, ctx):
        """`x not in y` / `x not contains y`.

        Without this the negated form fell through to the generic child
        aggregation and came back as a plain ``[left, right]`` list, which then
        landed in the middle of a serialized expression.
        """
        operation = self._membership_operation(ctx)
        if operation is None:
            return None
        return TriccOperation(TriccOperator.NOT, [operation])

    def visitBetweenExpression(self, ctx):
        ref = self.visit(ctx.expression(0))
        lower = self.visit(ctx.expression(1))
        higher = self.visit(ctx.expression(2))
        op = TriccOperation(TriccOperator.BETWEEN)
        op.reference = [ref, lower, higher]
        return op

    def visitBooleanExpression(self, ctx):
        expr = self.visit(ctx.expression())
        params = [c.getText() for c in list(ctx.getChildren())[2:]]
        op = TriccOperation(
            operator = {
            'true': TriccOperator.ISTRUE,
            'false': TriccOperator.ISFALSE,
            'null': TriccOperator.ISNULL
            }[params[-1]],
            reference = [expr]
        )
        
        if params[0] == 'not':
            op = TriccOperation(
                operator = TriccOperator.NOT,
                reference = [op]
            )
    
        return op

    def visitExistenceExpression(self, ctx):
        expr = self.visit(ctx.expression())
        op = TriccOperation(TriccOperator.EXISTS)
        op.reference = [expr]
        return op

    def visitAndExpression(self, ctx):
        return self.__std_operator(TriccOperator.AND, ctx)

    def visitOrExpression(self, ctx):
        return self.__std_operator(TriccOperator.OR, ctx)
    
    def __std_operator(self, operator, ctx):
        if hasattr(ctx, 'expression'):
            left = self.visit(ctx.expression(0))
            right = self.visit(ctx.expression(1))
        elif hasattr(ctx, 'expressionTerm'):
            left = self.visit(ctx.expressionTerm(0))
            right = self.visit(ctx.expressionTerm(1))
        op = TriccOperation(operator)
        op.reference = [left, right]
        return op

    def visitNotExpression(self, ctx):
        expr = self.visit(ctx.expression())
        op = TriccOperation(TriccOperator.NOT)
        op.reference = [expr]
        return op

    def visitIsTrueOrFalseExpression(self, ctx):
        expr = self.visit(ctx.expression())
        op = TriccOperation(TriccOperator.ISTRUE if ctx.TRUE() else TriccOperator.ISFALSE)
        op.reference = [expr]
        return op

    def visitInequalityExpression(self, ctx):
        return self.visitExpressionComparison(ctx)

    def visitNumberLiteral(self, ctx):
        value = float(ctx.getText())
        value_int = int(value)
        return TriccStatic(value=value_int if value == value_int else value)

    def visitStringLiteral(self, ctx):
        return TriccStatic(value=ctx.getText().strip("'"))

    def visitExpressionComparison(self, ctx):
        left = self.visit(ctx.expression(0))
        right = self.visit(ctx.expression(1))
        op_text = ctx.getChild(1).getText()
        op_map = {
            '<': TriccOperator.LESS,
            '<=': TriccOperator.LESS_OR_EQUAL,
            '>': TriccOperator.MORE,
            '>=': TriccOperator.MORE_OR_EQUAL,
            '=': TriccOperator.EQUAL,
            '!=': TriccOperator.NOTEQUAL
        }
        op = TriccOperation(op_map[op_text])
        op.reference = [left, right]
        return op

    def visitInvocationExpression(self, ctx):
        raise NotImplementedError('Invocation not supported')
    
    def visitIndexerExpression(self, ctx):
        raise NotImplementedError('Indexer not supported')
    
    def visitCastExpression(self, ctx):
        # TODO
        raise NotImplementedError('Cast not supported')
    
    def visitPolarityExpressionTerm(self, ctx):
        if ctx.getChild(0).getText() == '-':
            return TriccOperation(TriccOperator.MINUS, [self.visit(ctx.getChild(1))])
    
    def visitMultiplicationExpressionTerm(self, ctx):
        op_text = ctx.getChild(1).getText()
        op_map = {
            '*': TriccOperator.MULTIPLIED,
            'div': TriccOperator.DIVIDED,
            '/': TriccOperator.DIVIDED,
            '%': TriccOperator.MODULO,
            'mod': TriccOperator.MODULO,
        }
        return self.__std_operator(op_map.get(op_text), ctx)
    
    def visitAdditionExpressionTerm(self, ctx):
        op_text = ctx.getChild(1).getText()
        op_map = {
            '+': TriccOperator.PLUS,
            '-': TriccOperator.MINUS,
            '&': TriccOperator.AND
        }
        return self.__std_operator(op_map.get(op_text), ctx)

    
    def visitTypeExpression(self, ctx):
        to_type = ctx.getChild(2).getText()
        expression = self.visit(ctx.getChild(0))
        if to_type == 'int' or to_type == 'integer':
            return TriccOperation(TriccOperator.CAST_INTEGER, [expression])
        elif to_type == 'float' or to_type == 'number':
            return TriccOperation(TriccOperator.CAST_NUMBER, [expression])
        elif to_type == 'date':
            return TriccOperation(TriccOperator.CAST_DATE, [expression])
        else:
            raise NotImplementedError(f'cast {to_type} not supported')
    
    def visitUnionExpression(self, ctx):
        raise NotImplementedError('union not supported')

    def visitQuantity(self, ctx):
        # TODO
        raise NotImplementedError('Indexer not supported')

    def visitUnit(self, ctx):
        raise NotImplementedError('Indexer not supported')

    def visistDateTimePrecision(self, ctx):
        # TODO
        raise NotImplementedError('Indexer not supported')

    def visitPluralDateTimePrecision(self, ctx):
        # TODO
        raise NotImplementedError('Indexer not supported')

    #def visitQualifiedIdentifier(self, ctx):
    #    raise NotImplementedError('qualifiedIdentifier not supported')

    def visitTypeSpecifier(self, ctx):
        raise NotImplementedError('typeSpecifier not supported')

    def visitRetrieve(self, ctx):
        # TODO
        raise NotImplementedError('retrieve not supported')
    
    def visitEqualityExpression(self, ctx):
        return self.visitExpressionComparison(ctx)

    def visitCaseExpressionTerm(self, ctx, operator=TriccOperator.CASE):
        op = TriccOperation(operator)
        op.reference = []
        for child in ctx.getChildren():
            c = self.visit(child)
            if c:
                op.reference.append(c)
        return op

    def visitCaseExpressionItem(self, ctx):
        test = self.visit(ctx.expression(0))
        result = self.visit(ctx.expression(1))
        return [test, result]

    def visitIfThenElseExpressionTerm(self, ctx):
        condition = self.visit(ctx.expression(0))
        true_value = self.visit(ctx.expression(1))
        false_value = self.visit(ctx.expression(2))
        op = TriccOperation(TriccOperator.IF)
        op.reference = [condition, true_value, false_value]
        return op
    
    
from antlr4.error.ErrorListener import ErrorListener

class CQLErrorListener(ErrorListener):
    context = None
    def __init__(self, context=None):
        super(CQLErrorListener, self).__init__()
        self.errors = []
        self.context = context

    def syntaxError(self, recognizer, offendingSymbol, line, column, msg, e):
        error = f"{self.context} \n" if self.context else ''
        error += f"Line {line}:{column} - {msg}"
        self.errors.append(error)

def transform_cql_to_operation(cql_input, context=None):
    cql_input = f"""
    library runner
    
    define calc:
        {cql_input}
    """
    input_stream = InputStream(chr(10).join(cql_input.split('\n')))
    lexer = cqlLexer(input_stream)
    stream = CommonTokenStream(lexer)
    parser = cqlParser(stream)

    # Remove default error listeners and add custom listener
    parser.removeErrorListeners()
    error_listener = CQLErrorListener(context)
    parser.addErrorListener(error_listener)

    tree = parser.library()

    # Check for errors
    if error_listener.errors:
        for error in error_listener.errors:
            print(f"CQL Grammar Error: {error}")
        return None  # Or handle errors as appropriate for your use case

    # If no errors, proceed with visitor
    visitor = cqlToXlsFormVisitor()
    visitor.visit(tree)
    operation = visitor.xlsform_rows[0]['calculation']
    unsupported = find_unvisited_operand(operation)
    if unsupported is not None:
        # A grammar rule with no visitor falls back to aggregating its children
        # into a plain list. Serializing that would splice a Python list repr into
        # the middle of an expression, so refuse it here instead.
        logger.error(
            f"{context or 'cql'}: unsupported construct in '{cql_input.strip()}' "
            f"produced a raw operand list {unsupported}"
        )
        return None
    return operation


#: operators whose reference legitimately holds lists (one list per branch)
LIST_OPERAND_OPERATORS = {TriccOperator.CASE, TriccOperator.IFS, TriccOperator.LIST_IF}


def find_unvisited_operand(operation, depth=0):
    """First raw list operand under an operator that does not expect one."""
    if depth > 24 or not isinstance(operation, TriccOperation):
        return None
    allows_lists = operation.operator in LIST_OPERAND_OPERATORS
    for reference in operation.reference or []:
        if isinstance(reference, list):
            if not allows_lists:
                return [str(item) for item in reference]
            for item in reference:
                found = find_unvisited_operand(item, depth + 1)
                if found is not None:
                    return found
            continue
        found = find_unvisited_operand(reference, depth + 1)
        if found is not None:
            return found
    return None

def transform_cql_lib_to_operations(cql_input):
    input_stream = InputStream(cql_input)
    lexer = cqlLexer(input_stream)
    stream = CommonTokenStream(lexer)
    parser = cqlParser(stream)
    tree = parser.library()
    visitor = cqlToXlsFormVisitor()
    visitor.visit(tree)
    return visitor.xlsform_rows
