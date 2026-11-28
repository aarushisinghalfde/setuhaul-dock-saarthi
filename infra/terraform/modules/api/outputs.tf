output "api_id" { value = aws_apigatewayv2_api.http.id }
output "api_endpoint" { value = aws_apigatewayv2_api.http.api_endpoint }
# Depends only on the API resource (keeps the cognito <- web <- api graph acyclic; see root main.tf).
output "api_domain" { value = replace(aws_apigatewayv2_api.http.api_endpoint, "https://", "") }
output "execution_arn" { value = aws_apigatewayv2_api.http.execution_arn }
output "function_arn" { value = aws_lambda_function.gateway.arn }
output "function_name" { value = aws_lambda_function.gateway.function_name }
output "role_arn" { value = aws_iam_role.lambda.arn }
