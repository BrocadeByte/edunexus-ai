package io.github.brocadebyte.edunexus.promotion.service.impl;

import com.baomidou.mybatisplus.extension.service.impl.ServiceImpl;
import io.github.brocadebyte.edunexus.promotion.domain.po.CouponScope;
import io.github.brocadebyte.edunexus.promotion.mapper.CouponScopeMapper;
import io.github.brocadebyte.edunexus.promotion.service.ICouponScopeService;
import org.springframework.stereotype.Service;

/**
 * <p>
 * 优惠券作用范围信息 服务实现类
 * </p>
 *
 * @author 虎哥
 */
@Service
public class CouponScopeServiceImpl extends ServiceImpl<CouponScopeMapper, CouponScope> implements ICouponScopeService {
}
