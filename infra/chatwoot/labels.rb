# Registers every label the agent and the SLA checker set, so editing labels in the
# Chatwoot UI does not drop them. Idempotent: creates missing labels, fixes colors.
# Run (runbook, Lab 9): docker compose exec -T rails bundle exec rails runner "$(cat labels.rb)"
account = Account.find(1)
groups = {
  "team" => ["#6b7280", %w[billing technical account]],
  "cat" => ["#257de0", %w[billing-payment refund plans-pricing account-access privacy-data bug-error how-to integrations-api other]],
  "int" => ["#8b5cf6", %w[question problem-report action-request complaint feedback other]],
  "urg" => ["#f59e0b", %w[low medium high]],
  "lang" => ["#14b8a6", %w[en pt other]],
  "plan" => ["#16a34a", %w[free starter pro business]],
  "sla" => ["#dc2626", %w[warning breached]],
  "refund" => ["#dc2626", %w[over-50]],
}
sidebar = %w[plan sla refund]
groups.each do |prefix, (color, names)|
  names.each do |name|
    label = account.labels.find_or_initialize_by(title: "#{prefix}-#{name}")
    label.update!(color: color, show_on_sidebar: sidebar.include?(prefix))
  end
end
puts account.labels.count
