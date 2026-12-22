package io.github.brocadebyte.edunexus.api.config;

import io.github.brocadebyte.edunexus.api.client.learning.fallback.LearningClientFallback;
import io.github.brocadebyte.edunexus.api.client.promotion.fallback.PromotionClientFallback;
import io.github.brocadebyte.edunexus.api.client.remark.fallback.RemarkClientFallback;
import io.github.brocadebyte.edunexus.api.client.trade.fallback.TradeClientFallback;
import io.github.brocadebyte.edunexus.api.client.user.fallback.UserClientFallback;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class FallbackConfig {
    @Bean
    public LearningClientFallback learningClientFallback(){
        return new LearningClientFallback();
    }

    @Bean
    public TradeClientFallback tradeClientFallback(){
        return new TradeClientFallback();
    }

    @Bean
    public UserClientFallback userClientFallback(){
        return new UserClientFallback();
    }

    @Bean
    public RemarkClientFallback remarkClientFallback(){
        return new RemarkClientFallback();
    }

    @Bean
    public PromotionClientFallback promotionClientFallback(){
        return new PromotionClientFallback();
    }
}
