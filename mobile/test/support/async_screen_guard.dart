import 'package:analyzer/dart/analysis/results.dart';
import 'package:analyzer/dart/analysis/utilities.dart';
import 'package:analyzer/dart/ast/ast.dart';
import 'package:analyzer/dart/ast/token.dart';
import 'package:analyzer/dart/ast/visitor.dart';
import 'package:analyzer/source/line_info.dart';

/// Whether a finding is a `ref.<anything>` access or a `setState(...)` call.
enum AsyncScreenGuardKind {
  ref,
  setState,
}

/// A single unguarded `ref` or `setState` use after an `await` inside a
/// `State` or `ConsumerState` subclass.
class AsyncScreenGuardFinding {
  const AsyncScreenGuardFinding({
    required this.file,
    required this.line,
    required this.className,
    required this.methodName,
    required this.kind,
  });

  final String file;
  final int line;
  final String className;
  final String methodName;
  final AsyncScreenGuardKind kind;

  /// Stable baseline key without line numbers:
  /// `"relative/path.dart Class.method kind"`.
  String get baselineKey => '$file $className.$methodName ${kind.name}';

  @override
  String toString() =>
      '$file:$line $className.$methodName (${kind.name})';

  @override
  bool operator ==(Object other) =>
      other is AsyncScreenGuardFinding &&
      other.file == file &&
      other.line == line &&
      other.className == className &&
      other.methodName == methodName &&
      other.kind == kind;

  @override
  int get hashCode => Object.hash(file, line, className, methodName, kind);
}

/// Parses [source] (syntax only) and returns every unguarded `ref.<anything>`
/// or `setState(...)` use after an `await` inside classes that extend
/// `State<...>` or `ConsumerState<...>`.
List<AsyncScreenGuardFinding> scanAsyncScreenSource(
  String source,
  String fileName,
) {
  final ParseStringResult parsed = parseString(
    content: source,
    path: fileName,
    throwIfDiagnostics: false,
  );
  final List<AsyncScreenGuardFinding> findings = <AsyncScreenGuardFinding>[];
  final _UnitVisitor visitor = _UnitVisitor(
    fileName: fileName,
    lineInfo: parsed.lineInfo,
    findings: findings,
  );
  parsed.unit.accept(visitor);
  findings.sort((AsyncScreenGuardFinding a, AsyncScreenGuardFinding b) {
    final int lineCmp = a.line.compareTo(b.line);
    if (lineCmp != 0) return lineCmp;
    final int classCmp = a.className.compareTo(b.className);
    if (classCmp != 0) return classCmp;
    final int methodCmp = a.methodName.compareTo(b.methodName);
    if (methodCmp != 0) return methodCmp;
    return a.kind.index.compareTo(b.kind.index);
  });
  return findings;
}

class _UnitVisitor extends RecursiveAstVisitor<void> {
  _UnitVisitor({
    required this.fileName,
    required this.lineInfo,
    required this.findings,
  });

  final String fileName;
  final LineInfo lineInfo;
  final List<AsyncScreenGuardFinding> findings;

  @override
  void visitClassDeclaration(ClassDeclaration node) {
    final String? superName = node.extendsClause?.superclass.name.lexeme;
    if (superName != 'State' && superName != 'ConsumerState') {
      return;
    }
    final String className = node.namePart.typeName.lexeme;
    final ClassBody body = node.body;
    if (body is! BlockClassBody) return;

    final Set<String> mountedGetters = <String>{};
    final Set<String> mountedMethods = <String>{};
    for (final ClassMember member in body.members) {
      if (member is MethodDeclaration && !member.body.isAsynchronous) {
        final Expression? returned = _singleReturnedExpression(member.body);
        if (returned != null && _isAndChainContainingMounted(returned)) {
          if (member.isGetter) {
            mountedGetters.add(member.name.lexeme);
          } else if (!member.isSetter) {
            mountedMethods.add(member.name.lexeme);
          }
        }
      }
    }

    for (final ClassMember member in body.members) {
      if (member is MethodDeclaration) {
        final String methodName = member.name.lexeme;
        final Set<String> params = _parameterNames(member.parameters);
        _analyzeFunctionBody(
          body: member.body,
          className: className,
          methodName: methodName,
          shadowed: params,
          mountedGetters: mountedGetters,
          mountedMethods: mountedMethods,
        );
      } else if (member is FieldDeclaration) {
        for (final VariableDeclaration variable in member.fields.variables) {
          final Expression? init = variable.initializer;
          if (init != null) {
            _scanForNestedAsyncFunctions(
              node: init,
              className: className,
              methodName: variable.name.lexeme,
              shadowed: const <String>{},
              mountedGetters: mountedGetters,
              mountedMethods: mountedMethods,
            );
          }
        }
      } else if (member is ConstructorDeclaration) {
        final String methodName = member.name?.lexeme ?? className;
        final Set<String> params = _parameterNames(member.parameters);
        _scanForNestedAsyncFunctions(
          node: member.body,
          className: className,
          methodName: methodName,
          shadowed: params,
          mountedGetters: mountedGetters,
          mountedMethods: mountedMethods,
        );
      }
    }
  }

  void _analyzeFunctionBody({
    required FunctionBody body,
    required String className,
    required String methodName,
    required Set<String> shadowed,
    required Set<String> mountedGetters,
    required Set<String> mountedMethods,
  }) {
    if (!body.isAsynchronous) {
      _scanForNestedAsyncFunctions(
        node: body,
        className: className,
        methodName: methodName,
        shadowed: shadowed,
        mountedGetters: mountedGetters,
        mountedMethods: mountedMethods,
      );
      return;
    }

    final _AsyncBodyAnalyzer analyzer = _AsyncBodyAnalyzer(
      fileName: fileName,
      lineInfo: lineInfo,
      className: className,
      methodName: methodName,
      initialShadowed: shadowed,
      mountedGetters: mountedGetters,
      mountedMethods: mountedMethods,
      onNestedAsync: (FunctionBody nestedBody, Set<String> nestedShadowed) {
        _analyzeFunctionBody(
          body: nestedBody,
          className: className,
          methodName: methodName,
          shadowed: nestedShadowed,
          mountedGetters: mountedGetters,
          mountedMethods: mountedMethods,
        );
      },
      onNestedSync: (FunctionBody nestedBody, Set<String> nestedShadowed) {
        _scanForNestedAsyncFunctions(
          node: nestedBody,
          className: className,
          methodName: methodName,
          shadowed: nestedShadowed,
          mountedGetters: mountedGetters,
          mountedMethods: mountedMethods,
        );
      },
    );
    analyzer.analyze(body);
    findings.addAll(analyzer.findings);
  }

  void _scanForNestedAsyncFunctions({
    required AstNode node,
    required String className,
    required String methodName,
    required Set<String> shadowed,
    required Set<String> mountedGetters,
    required Set<String> mountedMethods,
  }) {
    final _NestedAsyncFinder finder = _NestedAsyncFinder(
      initialShadowed: shadowed,
      onAsyncBody: (FunctionBody body, Set<String> bodyShadowed) {
        _analyzeFunctionBody(
          body: body,
          className: className,
          methodName: methodName,
          shadowed: bodyShadowed,
          mountedGetters: mountedGetters,
          mountedMethods: mountedMethods,
        );
      },
    );
    node.accept(finder);
  }
}

class _NestedAsyncFinder extends RecursiveAstVisitor<void> {
  _NestedAsyncFinder({
    required Set<String> initialShadowed,
    required this.onAsyncBody,
  }) : _shadowed = Set<String>.of(initialShadowed);

  final void Function(FunctionBody body, Set<String> shadowed) onAsyncBody;
  final Set<String> _shadowed;

  @override
  void visitFunctionExpression(FunctionExpression node) {
    final Set<String> childShadowed = <String>{
      ..._shadowed,
      ..._parameterNames(node.parameters),
    };
    if (node.body.isAsynchronous) {
      onAsyncBody(node.body, childShadowed);
    } else {
      final _NestedAsyncFinder nested = _NestedAsyncFinder(
        initialShadowed: childShadowed,
        onAsyncBody: onAsyncBody,
      );
      node.body.accept(nested);
    }
  }

  @override
  void visitFunctionDeclaration(FunctionDeclaration node) {
    visitFunctionExpression(node.functionExpression);
  }
}

class _Flow {
  const _Flow({
    required this.normal,
    this.breakNeedsCheck,
    this.continueNeedsCheck,
  });

  /// `null` means normal fallthrough is unreachable (abrupt exit).
  final bool? normal;
  final bool? breakNeedsCheck;
  final bool? continueNeedsCheck;
}

class _CondFlow {
  const _CondFlow({
    required this.whenTrue,
    required this.whenFalse,
  });

  final bool whenTrue;
  final bool whenFalse;
}

class _AsyncBodyAnalyzer {
  _AsyncBodyAnalyzer({
    required this.fileName,
    required this.lineInfo,
    required this.className,
    required this.methodName,
    required Set<String> initialShadowed,
    required Set<String> mountedGetters,
    required Set<String> mountedMethods,
    required this.onNestedAsync,
    required this.onNestedSync,
  })  : _shadowed = Set<String>.of(initialShadowed),
        _mountedGetters = mountedGetters,
        _mountedMethods = mountedMethods;

  final String fileName;
  final LineInfo lineInfo;
  final String className;
  final String methodName;
  final Set<String> _shadowed;
  final Set<String> _mountedGetters;
  final Set<String> _mountedMethods;
  final void Function(FunctionBody body, Set<String> shadowed) onNestedAsync;
  final void Function(FunctionBody body, Set<String> shadowed) onNestedSync;

  final Map<(int, AsyncScreenGuardKind), AsyncScreenGuardFinding> _found =
      <(int, AsyncScreenGuardKind), AsyncScreenGuardFinding>{};
  final Set<int> _visitedNestedBodies = <int>{};

  Iterable<AsyncScreenGuardFinding> get findings => _found.values;

  void analyze(FunctionBody body) {
    if (body is BlockFunctionBody) {
      _visitBlock(body.block, false);
    } else if (body is ExpressionFunctionBody) {
      _visitExpression(body.expression, false);
    }
  }

  void _record(int offset, AsyncScreenGuardKind kind) {
    final (int, AsyncScreenGuardKind) key = (offset, kind);
    if (_found.containsKey(key)) return;
    final int line = lineInfo.getLocation(offset).lineNumber;
    _found[key] = AsyncScreenGuardFinding(
      file: fileName,
      line: line,
      className: className,
      methodName: methodName,
      kind: kind,
    );
  }

  static bool? _join(bool? a, bool? b) {
    if (a == null) return b;
    if (b == null) return a;
    return a || b;
  }

  _Flow _visitBlock(Block block, bool input) {
    final Set<String> savedShadowed = Set<String>.of(_shadowed);
    bool? current = input;
    bool? brk;
    bool? cont;
    for (final Statement stmt in block.statements) {
      if (current == null) break;
      final _Flow res = _visitStatement(stmt, current);
      current = res.normal;
      brk = _join(brk, res.breakNeedsCheck);
      cont = _join(cont, res.continueNeedsCheck);
    }
    _shadowed
      ..clear()
      ..addAll(savedShadowed);
    return _Flow(
      normal: current,
      breakNeedsCheck: brk,
      continueNeedsCheck: cont,
    );
  }

  _Flow _visitStatement(Statement stmt, bool input) {
    if (stmt is Block) {
      return _visitBlock(stmt, input);
    }
    if (stmt is ExpressionStatement) {
      final Expression expr = stmt.expression;
      final bool after = _visitExpression(expr, input);
      if (expr is ThrowExpression || expr is RethrowExpression) {
        return const _Flow(normal: null);
      }
      return _Flow(normal: after);
    }
    if (stmt is VariableDeclarationStatement) {
      bool current = input;
      for (final VariableDeclaration v in stmt.variables.variables) {
        if (v.initializer != null) {
          current = _visitExpression(v.initializer!, current);
        }
        _shadowed.add(v.name.lexeme);
      }
      return _Flow(normal: current);
    }
    if (stmt is PatternVariableDeclarationStatement) {
      final bool after = _visitExpression(stmt.declaration.expression, input);
      return _Flow(normal: after);
    }
    if (stmt is ReturnStatement) {
      if (stmt.expression != null) {
        _visitExpression(stmt.expression!, input);
      }
      return const _Flow(normal: null);
    }
    if (stmt is BreakStatement) {
      return _Flow(normal: null, breakNeedsCheck: input);
    }
    if (stmt is ContinueStatement) {
      return _Flow(normal: null, continueNeedsCheck: input);
    }
    if (stmt is IfStatement) {
      return _visitIfStatement(stmt, input);
    }
    if (stmt is ForStatement) {
      return _visitForStatement(stmt, input);
    }
    if (stmt is WhileStatement) {
      return _visitWhileStatement(stmt, input);
    }
    if (stmt is DoStatement) {
      return _visitDoStatement(stmt, input);
    }
    if (stmt is SwitchStatement) {
      return _visitSwitchStatement(stmt, input);
    }
    if (stmt is TryStatement) {
      return _visitTryStatement(stmt, input);
    }
    if (stmt is LabeledStatement) {
      return _visitStatement(stmt.statement, input);
    }
    if (stmt is FunctionDeclarationStatement) {
      _handleNestedFunction(stmt.functionDeclaration.functionExpression);
      return _Flow(normal: input);
    }
    if (stmt is YieldStatement) {
      final bool after = _visitExpression(stmt.expression, input);
      return _Flow(normal: after);
    }
    if (stmt is AssertStatement) {
      bool current = _visitExpression(stmt.condition, input);
      if (stmt.message != null) {
        current = _visitExpression(stmt.message!, current);
      }
      return _Flow(normal: current);
    }
    if (stmt is EmptyStatement) {
      return _Flow(normal: input);
    }
    return _Flow(normal: input);
  }

  _Flow _visitIfStatement(IfStatement stmt, bool input) {
    final _CondFlow cond;
    if (stmt.caseClause == null) {
      cond = _visitCondition(stmt.expression, input);
    } else {
      final bool afterExpr = _visitExpression(stmt.expression, input);
      final WhenClause? whenClause = stmt.caseClause!.guardedPattern.whenClause;
      if (whenClause != null) {
        cond = _visitCondition(whenClause.expression, afterExpr);
      } else {
        cond = _CondFlow(whenTrue: afterExpr, whenFalse: afterExpr);
      }
    }

    final _Flow thenFlow = _visitStatement(stmt.thenStatement, cond.whenTrue);
    final _Flow elseFlow = stmt.elseStatement != null
        ? _visitStatement(stmt.elseStatement!, cond.whenFalse)
        : _Flow(normal: cond.whenFalse);

    return _Flow(
      normal: _join(thenFlow.normal, elseFlow.normal),
      breakNeedsCheck: _join(thenFlow.breakNeedsCheck, elseFlow.breakNeedsCheck),
      continueNeedsCheck:
          _join(thenFlow.continueNeedsCheck, elseFlow.continueNeedsCheck),
    );
  }

  _Flow _visitForStatement(ForStatement stmt, bool input) {
    final ForLoopParts parts = stmt.forLoopParts;
    bool beforeLoop = input;

    if (parts is ForPartsWithDeclarations) {
      for (final VariableDeclaration v in parts.variables.variables) {
        if (v.initializer != null) {
          beforeLoop = _visitExpression(v.initializer!, beforeLoop);
        }
      }
    } else if (parts is ForPartsWithExpression) {
      if (parts.initialization != null) {
        beforeLoop = _visitExpression(parts.initialization!, beforeLoop);
      }
    } else if (parts is ForEachParts) {
      beforeLoop = _visitExpression(parts.iterable, beforeLoop);
    }

    if (stmt.awaitKeyword != null) {
      beforeLoop = true;
    }

    bool entry = beforeLoop;
    bool? exitNormal;
    bool? brk;

    for (int pass = 0; pass < 2; pass++) {
      bool bodyEntry = entry;
      bool condFalse = entry;

      if (parts is ForParts && parts.condition != null) {
        final _CondFlow cond = _visitCondition(parts.condition!, entry);
        bodyEntry = cond.whenTrue;
        condFalse = cond.whenFalse;
      }

      final _Flow bodyFlow = _visitStatement(stmt.body, bodyEntry);
      brk = _join(brk, bodyFlow.breakNeedsCheck);

      bool? backEdge = _join(bodyFlow.normal, bodyFlow.continueNeedsCheck);
      if (backEdge != null && parts is ForParts) {
        bool afterUpdaters = backEdge;
        for (final Expression updater in parts.updaters) {
          afterUpdaters = _visitExpression(updater, afterUpdaters);
        }
        backEdge = afterUpdaters;
      }
      if (stmt.awaitKeyword != null && backEdge != null) {
        backEdge = true;
      }

      exitNormal = _join(condFalse, brk);
      final bool nextEntry = entry || (backEdge ?? false);
      if (nextEntry == entry) break;
      entry = nextEntry;
    }

    return _Flow(normal: exitNormal);
  }

  _Flow _visitWhileStatement(WhileStatement stmt, bool input) {
    bool entry = input;
    bool? exitNormal;
    bool? brk;

    for (int pass = 0; pass < 2; pass++) {
      final _CondFlow cond = _visitCondition(stmt.condition, entry);
      final _Flow bodyFlow = _visitStatement(stmt.body, cond.whenTrue);
      brk = _join(brk, bodyFlow.breakNeedsCheck);

      final bool? backEdge = _join(bodyFlow.normal, bodyFlow.continueNeedsCheck);
      exitNormal = _join(cond.whenFalse, brk);

      final bool nextEntry = entry || (backEdge ?? false);
      if (nextEntry == entry) break;
      entry = nextEntry;
    }

    return _Flow(normal: exitNormal);
  }

  _Flow _visitDoStatement(DoStatement stmt, bool input) {
    bool entry = input;
    bool? exitNormal;
    bool? brk;

    for (int pass = 0; pass < 2; pass++) {
      final _Flow bodyFlow = _visitStatement(stmt.body, entry);
      brk = _join(brk, bodyFlow.breakNeedsCheck);

      final bool? toCond = _join(bodyFlow.normal, bodyFlow.continueNeedsCheck);
      if (toCond == null) {
        exitNormal = brk;
        break;
      }
      final _CondFlow cond = _visitCondition(stmt.condition, toCond);
      exitNormal = _join(cond.whenFalse, brk);

      final bool nextEntry = entry || cond.whenTrue;
      if (nextEntry == entry) break;
      entry = nextEntry;
    }

    return _Flow(normal: exitNormal);
  }

  _Flow _visitSwitchStatement(SwitchStatement stmt, bool input) {
    final bool afterExpr = _visitExpression(stmt.expression, input);
    bool? outNormal;
    bool? outContinue;
    bool hasDefault = false;

    for (final SwitchMember member in stmt.members) {
      if (member is SwitchDefault) {
        hasDefault = true;
      }
      if (member.statements.isEmpty) continue;
      bool? current = afterExpr;
      for (final Statement s in member.statements) {
        if (current == null) break;
        final _Flow res = _visitStatement(s, current);
        current = res.normal;
        outNormal = _join(outNormal, res.breakNeedsCheck);
        outContinue = _join(outContinue, res.continueNeedsCheck);
      }
      outNormal = _join(outNormal, current);
    }

    if (!hasDefault) {
      outNormal = _join(outNormal, afterExpr);
    }

    return _Flow(
      normal: outNormal,
      continueNeedsCheck: outContinue,
    );
  }

  _Flow _visitTryStatement(TryStatement stmt, bool input) {
    final bool tryHasAwait = _containsAwaitInCurrentFunction(stmt.body);
    final _Flow tryFlow = _visitBlock(stmt.body, input);

    final bool catchEntry = input || tryHasAwait;
    bool? postNormal = tryFlow.normal;
    bool? postBreak = tryFlow.breakNeedsCheck;
    bool? postContinue = tryFlow.continueNeedsCheck;
    bool anyCatchHasAwait = false;

    for (final CatchClause clause in stmt.catchClauses) {
      if (_containsAwaitInCurrentFunction(clause.body)) {
        anyCatchHasAwait = true;
      }
      final _Flow catchFlow = _visitBlock(clause.body, catchEntry);
      postNormal = _join(postNormal, catchFlow.normal);
      postBreak = _join(postBreak, catchFlow.breakNeedsCheck);
      postContinue = _join(postContinue, catchFlow.continueNeedsCheck);
    }

    final Block? finallyBlock = stmt.finallyBlock;
    if (finallyBlock == null) {
      return _Flow(
        normal: postNormal,
        breakNeedsCheck: postBreak,
        continueNeedsCheck: postContinue,
      );
    }

    final bool finallyHasAwait = _containsAwaitInCurrentFunction(finallyBlock);
    final bool finallyEntry = input || tryHasAwait || anyCatchHasAwait;
    final _Flow finallyFlow = _visitBlock(finallyBlock, finallyEntry);

    if (finallyFlow.normal == null) {
      return _Flow(
        normal: null,
        breakNeedsCheck: _join(postBreak, finallyFlow.breakNeedsCheck),
        continueNeedsCheck: _join(postContinue, finallyFlow.continueNeedsCheck),
      );
    }

    bool? applyFinally(bool? branch) {
      if (branch == null) return null;
      if (finallyFlow.normal == false) return false;
      if (finallyHasAwait) return true;
      return branch;
    }

    return _Flow(
      normal: applyFinally(postNormal),
      breakNeedsCheck: _join(
        applyFinally(postBreak),
        finallyFlow.breakNeedsCheck,
      ),
      continueNeedsCheck: _join(
        applyFinally(postContinue),
        finallyFlow.continueNeedsCheck,
      ),
    );
  }

  _CondFlow _visitCondition(Expression expr, bool input) {
    if (expr is ParenthesizedExpression) {
      return _visitCondition(expr.expression, input);
    }
    if (_isMountedExpression(expr)) {
      return _CondFlow(whenTrue: false, whenFalse: input);
    }
    if (expr is MethodInvocation && _isMountedHelperCall(expr)) {
      final bool afterArgs = _visitArgumentList(expr.argumentList, input);
      return _CondFlow(whenTrue: false, whenFalse: afterArgs);
    }
    if (expr is PrefixExpression && expr.operator.type == TokenType.BANG) {
      final _CondFlow inner = _visitCondition(expr.operand, input);
      return _CondFlow(whenTrue: inner.whenFalse, whenFalse: inner.whenTrue);
    }
    if (expr is BinaryExpression) {
      final TokenType op = expr.operator.type;
      if (op == TokenType.AMPERSAND_AMPERSAND) {
        final _CondFlow left = _visitCondition(expr.leftOperand, input);
        final _CondFlow right = _visitCondition(expr.rightOperand, left.whenTrue);
        return _CondFlow(
          whenTrue: right.whenTrue,
          whenFalse: left.whenFalse || right.whenFalse,
        );
      }
      if (op == TokenType.BAR_BAR) {
        final _CondFlow left = _visitCondition(expr.leftOperand, input);
        final _CondFlow right =
            _visitCondition(expr.rightOperand, left.whenFalse);
        return _CondFlow(
          whenTrue: left.whenTrue || right.whenTrue,
          whenFalse: right.whenFalse,
        );
      }
      if (op == TokenType.EQ_EQ || op == TokenType.BANG_EQ) {
        final bool isEq = op == TokenType.EQ_EQ;
        final Expression left = expr.leftOperand;
        final Expression right = expr.rightOperand;
        if (right is BooleanLiteral) {
          final _CondFlow inner = _visitCondition(left, input);
          final bool samePolarity = (isEq && right.value) || (!isEq && !right.value);
          return samePolarity
              ? inner
              : _CondFlow(whenTrue: inner.whenFalse, whenFalse: inner.whenTrue);
        }
        if (left is BooleanLiteral) {
          final _CondFlow inner = _visitCondition(right, input);
          final bool samePolarity = (isEq && left.value) || (!isEq && !left.value);
          return samePolarity
              ? inner
              : _CondFlow(whenTrue: inner.whenFalse, whenFalse: inner.whenTrue);
        }
      }
    }
    final bool after = _visitExpression(expr, input);
    return _CondFlow(whenTrue: after, whenFalse: after);
  }

  bool _visitExpression(Expression expr, bool input) {
    if (expr is AwaitExpression) {
      _visitExpression(expr.expression, input);
      return true;
    }
    if (expr is ParenthesizedExpression) {
      return _visitExpression(expr.expression, input);
    }
    if (expr is FunctionExpression) {
      _handleNestedFunction(expr);
      return input;
    }
    if (expr is ConditionalExpression) {
      final _CondFlow cond = _visitCondition(expr.condition, input);
      final bool afterThen = _visitExpression(expr.thenExpression, cond.whenTrue);
      final bool afterElse =
          _visitExpression(expr.elseExpression, cond.whenFalse);
      return afterThen || afterElse;
    }
    if (expr is BinaryExpression) {
      final TokenType op = expr.operator.type;
      if (op == TokenType.AMPERSAND_AMPERSAND) {
        final _CondFlow left = _visitCondition(expr.leftOperand, input);
        final bool afterRight = _visitExpression(expr.rightOperand, left.whenTrue);
        return left.whenFalse || afterRight;
      }
      if (op == TokenType.BAR_BAR) {
        final _CondFlow left = _visitCondition(expr.leftOperand, input);
        final bool afterRight =
            _visitExpression(expr.rightOperand, left.whenFalse);
        return left.whenTrue || afterRight;
      }
      if (op == TokenType.QUESTION_QUESTION) {
        final bool afterLeft = _visitExpression(expr.leftOperand, input);
        final bool afterRight = _visitExpression(expr.rightOperand, afterLeft);
        return afterLeft || afterRight;
      }
      final bool afterLeft = _visitExpression(expr.leftOperand, input);
      return _visitExpression(expr.rightOperand, afterLeft);
    }
    if (expr is MethodInvocation) {
      bool current = input;
      if (expr.target != null) {
        current = _visitExpression(expr.target!, current);
      }
      current = _visitArgumentList(expr.argumentList, current);
      if (current) {
        if (_isRefTarget(expr.target)) {
          _record(expr.offset, AsyncScreenGuardKind.ref);
        } else if (_isSetStateCall(expr)) {
          _record(expr.methodName.offset, AsyncScreenGuardKind.setState);
        }
      }
      return current;
    }
    if (expr is PrefixedIdentifier) {
      if (input &&
          expr.prefix.name == 'ref' &&
          !_shadowed.contains('ref')) {
        _record(expr.offset, AsyncScreenGuardKind.ref);
      }
      return input;
    }
    if (expr is PropertyAccess) {
      bool current = input;
      if (expr.target != null) {
        current = _visitExpression(expr.target!, current);
      }
      if (current && _isRefTarget(expr.target)) {
        _record(expr.offset, AsyncScreenGuardKind.ref);
      }
      return current;
    }
    if (expr is CascadeExpression) {
      bool current = _visitExpression(expr.target, input);
      final bool targetIsRef = _isRefTarget(expr.target);
      for (final Expression section in expr.cascadeSections) {
        if (targetIsRef && current) {
          _record(section.offset, AsyncScreenGuardKind.ref);
        }
        current = _visitExpression(section, current);
      }
      return current;
    }
    if (expr is InstanceCreationExpression) {
      return _visitArgumentList(expr.argumentList, input);
    }
    if (expr is FunctionExpressionInvocation) {
      bool current = _visitExpression(expr.function, input);
      return _visitArgumentList(expr.argumentList, current);
    }
    if (expr is AssignmentExpression) {
      bool current = _visitExpression(expr.leftHandSide, input);
      return _visitExpression(expr.rightHandSide, current);
    }
    if (expr is PrefixExpression) {
      return _visitExpression(expr.operand, input);
    }
    if (expr is PostfixExpression) {
      return _visitExpression(expr.operand, input);
    }
    if (expr is IndexExpression) {
      bool current = input;
      if (expr.target != null) {
        current = _visitExpression(expr.target!, current);
      }
      return _visitExpression(expr.index, current);
    }
    if (expr is AsExpression) {
      return _visitExpression(expr.expression, input);
    }
    if (expr is IsExpression) {
      return _visitExpression(expr.expression, input);
    }
    if (expr is ThrowExpression) {
      return _visitExpression(expr.expression, input);
    }
    if (expr is ListLiteral) {
      return _visitCollectionElements(expr.elements, input);
    }
    if (expr is SetOrMapLiteral) {
      return _visitCollectionElements(expr.elements, input);
    }
    if (expr is RecordLiteral) {
      bool current = input;
      for (final RecordLiteralField field in expr.fields) {
        current = _visitExpression(field.fieldExpression, current);
      }
      return current;
    }
    if (expr is StringInterpolation) {
      bool current = input;
      for (final InterpolationElement el in expr.elements) {
        if (el is InterpolationExpression) {
          current = _visitExpression(el.expression, current);
        }
      }
      return current;
    }
    if (expr is SwitchExpression) {
      final bool afterExpr = _visitExpression(expr.expression, input);
      bool result = false;
      for (final SwitchExpressionCase c in expr.cases) {
        bool caseInput = afterExpr;
        final WhenClause? whenClause = c.guardedPattern.whenClause;
        if (whenClause != null) {
          caseInput = _visitCondition(whenClause.expression, afterExpr).whenTrue;
        }
        result = _visitExpression(c.expression, caseInput) || result;
      }
      return result;
    }
    if (expr is PatternAssignment) {
      return _visitExpression(expr.expression, input);
    }
    return input;
  }

  bool _visitArgumentList(ArgumentList args, bool input) {
    bool current = input;
    for (final Argument arg in args.arguments) {
      current = _visitExpression(arg.argumentExpression, current);
    }
    return current;
  }

  bool _visitCollectionElements(List<CollectionElement> elements, bool input) {
    bool current = input;
    for (final CollectionElement el in elements) {
      current = _visitCollectionElement(el, current);
    }
    return current;
  }

  bool _visitCollectionElement(CollectionElement el, bool input) {
    if (el is Expression) {
      return _visitExpression(el, input);
    }
    if (el is MapLiteralEntry) {
      final bool afterKey = _visitExpression(el.key, input);
      return _visitExpression(el.value, afterKey);
    }
    if (el is SpreadElement) {
      return _visitExpression(el.expression, input);
    }
    if (el is IfElement) {
      final _CondFlow cond;
      if (el.caseClause == null) {
        cond = _visitCondition(el.expression, input);
      } else {
        final bool afterExpr = _visitExpression(el.expression, input);
        final WhenClause? whenClause = el.caseClause!.guardedPattern.whenClause;
        if (whenClause != null) {
          cond = _visitCondition(whenClause.expression, afterExpr);
        } else {
          cond = _CondFlow(whenTrue: afterExpr, whenFalse: afterExpr);
        }
      }
      final bool afterThen =
          _visitCollectionElement(el.thenElement, cond.whenTrue);
      final bool afterElse = el.elseElement != null
          ? _visitCollectionElement(el.elseElement!, cond.whenFalse)
          : cond.whenFalse;
      return afterThen || afterElse;
    }
    if (el is ForElement) {
      bool entry = input;
      final ForLoopParts parts = el.forLoopParts;
      if (parts is ForEachParts) {
        entry = _visitExpression(parts.iterable, entry);
      }
      if (el.awaitKeyword != null) {
        entry = true;
      }
      bool out = entry;
      for (int pass = 0; pass < 2; pass++) {
        final bool afterBody = _visitCollectionElement(el.body, entry);
        out = entry || afterBody;
        if (out == entry) break;
        entry = out;
      }
      return out;
    }
    return input;
  }

  void _handleNestedFunction(FunctionExpression expr) {
    if (!_visitedNestedBodies.add(expr.body.offset)) return;
    final Set<String> childShadowed = <String>{
      ..._shadowed,
      ..._parameterNames(expr.parameters),
    };
    if (expr.body.isAsynchronous) {
      onNestedAsync(expr.body, childShadowed);
    } else {
      onNestedSync(expr.body, childShadowed);
    }
  }

  bool _isRefTarget(Expression? target) {
    if (target == null) return false;
    final Expression unwrapped = _unwrapParens(target);
    if (unwrapped is SimpleIdentifier) {
      return unwrapped.name == 'ref' && !_shadowed.contains('ref');
    }
    if (unwrapped is PropertyAccess &&
        unwrapped.target is ThisExpression &&
        unwrapped.propertyName.name == 'ref') {
      return true;
    }
    return false;
  }

  bool _isSetStateCall(MethodInvocation expr) {
    if (expr.methodName.name != 'setState') return false;
    if (expr.target == null) {
      return !_shadowed.contains('setState');
    }
    return expr.target is ThisExpression;
  }

  bool _isMountedExpression(Expression expr) {
    final Expression unwrapped = _unwrapParens(expr);
    if (_isDirectMountedExpression(unwrapped)) {
      return true;
    }
    if (unwrapped is SimpleIdentifier) {
      return _mountedGetters.contains(unwrapped.name) &&
          !_shadowed.contains(unwrapped.name);
    }
    if (unwrapped is PropertyAccess && unwrapped.target is ThisExpression) {
      return _mountedGetters.contains(unwrapped.propertyName.name);
    }
    return false;
  }

  bool _isMountedHelperCall(MethodInvocation expr) {
    if (!_mountedMethods.contains(expr.methodName.name)) return false;
    if (expr.target == null) {
      return !_shadowed.contains(expr.methodName.name);
    }
    return expr.target is ThisExpression;
  }
}

Expression _unwrapParens(Expression expr) {
  Expression current = expr;
  while (current is ParenthesizedExpression) {
    current = current.expression;
  }
  return current;
}

bool _isDirectMountedExpression(Expression expr) {
  final Expression unwrapped = _unwrapParens(expr);
  if (unwrapped is SimpleIdentifier) {
    return unwrapped.name == 'mounted';
  }
  if (unwrapped is PrefixedIdentifier) {
    return unwrapped.prefix.name == 'context' &&
        unwrapped.identifier.name == 'mounted';
  }
  if (unwrapped is PropertyAccess) {
    if (unwrapped.propertyName.name != 'mounted') return false;
    final Expression? target = unwrapped.target;
    if (target is ThisExpression) return true;
    if (target is SimpleIdentifier && target.name == 'context') return true;
    if (target is PropertyAccess &&
        target.target is ThisExpression &&
        target.propertyName.name == 'context') {
      return true;
    }
  }
  return false;
}

Expression? _singleReturnedExpression(FunctionBody body) {
  if (body is ExpressionFunctionBody) {
    return body.expression;
  }
  if (body is BlockFunctionBody && body.block.statements.length == 1) {
    final Statement only = body.block.statements.single;
    if (only is ReturnStatement) {
      return only.expression;
    }
  }
  return null;
}

bool _isAndChainContainingMounted(Expression expr) {
  final Expression unwrapped = _unwrapParens(expr);
  if (_isDirectMountedExpression(unwrapped)) {
    return true;
  }
  if (unwrapped is BinaryExpression &&
      unwrapped.operator.type == TokenType.AMPERSAND_AMPERSAND) {
    return _isAndChainContainingMounted(unwrapped.leftOperand) ||
        _isAndChainContainingMounted(unwrapped.rightOperand);
  }
  return false;
}

bool _containsAwaitInCurrentFunction(AstNode node) {
  final _AwaitFinder finder = _AwaitFinder();
  node.accept(finder);
  return finder.found;
}

class _AwaitFinder extends RecursiveAstVisitor<void> {
  bool found = false;

  @override
  void visitAwaitExpression(AwaitExpression node) {
    found = true;
  }

  @override
  void visitForStatement(ForStatement node) {
    if (node.awaitKeyword != null) {
      found = true;
      return;
    }
    super.visitForStatement(node);
  }

  @override
  void visitForElement(ForElement node) {
    if (node.awaitKeyword != null) {
      found = true;
      return;
    }
    super.visitForElement(node);
  }

  @override
  void visitFunctionExpression(FunctionExpression node) {
    // Do not descend into nested closures.
  }

  @override
  void visitFunctionDeclaration(FunctionDeclaration node) {
    // Do not descend into nested local functions.
  }
}

Set<String> _parameterNames(FormalParameterList? params) {
  if (params == null) return const <String>{};
  final Set<String> names = <String>{};
  for (final FormalParameter p in params.parameters) {
    final Token? name = p.name;
    if (name != null) {
      names.add(name.lexeme);
    }
  }
  return names;
}
