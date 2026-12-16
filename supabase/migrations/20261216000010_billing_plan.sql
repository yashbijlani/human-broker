-- 0025_billing_plan: users.plan + Paddle customer/subscription/status columns.
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS plan VARCHAR(16) NOT NULL DEFAULT 'free';
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS paddle_customer_id VARCHAR(64);
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS paddle_subscription_id VARCHAR(64);
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS subscription_status VARCHAR(24);
